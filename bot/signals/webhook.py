"""HTTP webhook signal source — receive signals pushed from any platform."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List
from urllib.parse import urlparse

from bot.models import Signal
from bot.signals.base import SignalSource
from bot.signals.parser import parse_signal
from bot.utils.logger import get_logger

log = get_logger("bot.signals.webhook")


class WebhookSignalSource(SignalSource):
    name = "webhook"

    def __init__(self, port: int = 8787, path: str = "/signal", host: str = "0.0.0.0") -> None:
        self.port, self.path, self.host = port, path, host
        self._queue: List[Signal] = []
        self._lock = threading.Lock()
        source = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                if urlparse(self.path).path != source.path:
                    self.send_response(404)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8", errors="replace")
                try:
                    obj = json.loads(body)
                except json.JSONDecodeError:
                    obj = {"text": body}

                if isinstance(obj, list):
                    items = obj
                else:
                    items = [obj]
                parsed_count = 0
                for item in items:
                    if isinstance(item, dict):
                        text = str(item.get("text", item.get("message", "")))
                        src = str(item.get("source", "webhook"))
                        author, url = item.get("author"), item.get("url")
                    else:
                        text, src, author, url = str(item), "webhook", None, None
                    sig = parse_signal(text, source=src, author=author, url=url)
                    if sig:
                        with source._lock:
                            source._queue.append(sig)
                        parsed_count += 1

                payload = json.dumps({"ok": True, "parsed": parsed_count}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self):  # noqa: N802
                if urlparse(self.path).path == "/health":
                    payload = b'{"ok": true}'
                    self.send_response(200)
                else:
                    payload = b'{"ok": true, "hint": "POST JSON to /signal"}'
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()
        log.info("Webhook listening on http://%s:%d/signal", self.host, self.port)

    def poll(self) -> List[Signal]:
        with self._lock:
            items, self._queue = self._queue, []
        return items

    def close(self) -> None:
        self._server.shutdown()
