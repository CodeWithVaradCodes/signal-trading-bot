"""Local web dashboard for the paper-trading bot.

    python -m bot.dashboard                       # dashboard only (reads saved state)
    python -m bot.dashboard --with-bot            # dashboard + live trading loop
    python -m bot.dashboard --with-bot --source mock --poll 5

Open http://127.0.0.1:8788 in a browser.
"""

from __future__ import annotations

import argparse
import json
import os
import mimetypes
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from bot import __version__
from bot.config import Config
from bot.main import apply_overrides, build_engine, build_parser, build_sources, run_bot
from bot.market.data import PriceFeed
from bot.models import Signal
from bot.signals.parser import parse_signal
from bot.utils.logger import get_logger, setup_logger

log = get_logger("bot.dashboard")

STATIC_DIR = Path(__file__).resolve().parent.parent / "dashboard"


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that stays quiet about clients dropping the connection."""

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1] if sys.exc_info() else None
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class DashboardServer:
    """Serves the UI and a small JSON API on localhost."""

    def __init__(
        self,
        engine,
        config: Config,
        running_flag: threading.Event,
        host: str = "127.0.0.1",
        port: int = 8788,
    ) -> None:
        self.engine = engine
        self.config = config
        self.running = running_flag
        self.host, self.port = host, port
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _send(self, code: int, body: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, code: int, obj) -> None:
                self._send(code, json.dumps(obj, default=str).encode(), "application/json; charset=utf-8")

            def do_GET(self):  # noqa: N802
                path = urlparse(self.path).path
                if path in ("/", "/index.html"):
                    return self._serve_file("index.html")
                if path in ("/app.js", "/styles.css"):
                    return self._serve_file(path.lstrip("/"))
                if path == "/api/health":
                    return self._json(200, {"ok": True, "version": __version__})
                if path == "/api/state":
                    try:
                        snap = server.engine.snapshot(server.config.symbols[:8])
                        snap.update({
                            "running": server.running.is_set(),
                            "mode": server.config.mode,
                            "sources": getattr(server.config, "sources", []),
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        })
                        return self._json(200, snap)
                    except Exception as exc:
                        return self._json(500, {"error": str(exc)})
                if path == "/api/prices":
                    try:
                        return self._json(200, server.engine.feed.get_prices(server.config.symbols))
                    except Exception as exc:
                        return self._json(500, {"error": str(exc)})
                return self._json(404, {"error": "not found"})

            def do_POST(self):  # noqa: N802
                path = urlparse(self.path).path
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
                if path == "/api/signal":
                    try:
                        obj = json.loads(raw) if raw else {}
                    except json.JSONDecodeError:
                        obj = {"text": raw}
                    text = str(obj.get("text", ""))
                    source = str(obj.get("source", "dashboard"))
                    sig: Optional[Signal] = parse_signal(text, source=source)
                    if not sig:
                        return self._json(200, {"ok": False, "error": "Could not parse symbol + direction from signal."})
                    server.engine.on_signal(sig)
                    return self._json(200, {"ok": True, "signal": sig.to_dict()})
                return self._json(404, {"error": "not found"})

            def do_HEAD(self):  # noqa: N802
                path = urlparse(self.path).path
                if path in ("/", "/index.html", "/app.js", "/styles.css"):
                    self._serve_file(path.lstrip("/") or "index.html")
                else:
                    self._send(404, b"", "text/plain")

            def _serve_file(self, name: str) -> None:
                file = STATIC_DIR / name
                if not file.exists():
                    return self._send(404, b"not found", "text/plain")
                body = file.read_bytes()
                ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or "javascript" in ctype:
                    ctype += "; charset=utf-8"
                self._send(200, body, ctype)

            def log_message(self, fmt: str, *args) -> None:
                pass

        self.httpd = QuietThreadingHTTPServer((host, port), Handler)

    def serve_forever(self) -> None:
        log.info("Dashboard ready at http://%s:%d", self.host, self.port)
        try:
            self.httpd.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass
        finally:
            self.httpd.server_close()

    def shutdown(self) -> None:
        self.httpd.shutdown()


def dashboard_main(argv=None) -> None:
    parser = build_parser()
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8788")), help="dashboard port (default $PORT or 8788)")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--with-bot", action="store_true", help="also run the trading loop")
    args = parser.parse_args(argv)

    cfg = Config.load(args.config)
    cfg = apply_overrides(cfg, args)
    setup_logger(cfg.log_level)

    log.info("Signal Trading Bot dashboard v%s", __version__)
    if cfg.mode == "live":
        from bot.main import check_live_gate
        check_live_gate(cfg, args)

    feed = PriceFeed()
    engine = build_engine(cfg, reset_state=args.reset_state)

    try:
        log.info("Live data check: %s = %.8f", cfg.symbols[0], feed.get_price(cfg.symbols[0]))
    except Exception as exc:
        log.warning("Live data unavailable: %s", exc)

    stop_event = threading.Event()
    running = threading.Event()
    bot_thread = None
    sources = []
    if args.with_bot:
        sources = build_sources(cfg, args)

        def loop():
            running.set()
            try:
                run_bot(cfg, feed, engine, sources, stop_event=stop_event)
            finally:
                running.clear()

        bot_thread = threading.Thread(target=loop, name="trading-loop", daemon=True)
        bot_thread.start()
        log.info("Trading loop started (sources: %s)", ", ".join(s.name for s in sources) or "none")

    # Plain attribute (not a config field) used only by the API payload.
    cfg.sources = [s.name for s in sources]

    server = DashboardServer(engine, cfg, running, host=args.host, port=args.port)
    try:
        server.serve_forever()
    finally:
        stop_event.set()
        if bot_thread:
            bot_thread.join(timeout=5)
        for s in sources:
            s.close()
        engine.persist()
        log.info("Dashboard stopped.")


if __name__ == "__main__":
    dashboard_main()
