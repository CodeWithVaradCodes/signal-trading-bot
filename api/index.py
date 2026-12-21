import json
import os
import sys
from urllib.parse import parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bot.config import Config
from bot.main import build_engine
from bot.market.data import PriceFeed
from bot.signals.stocktwits import StockTwitsSignalSource
from bot.signals.parser import parse_signal
from bot.utils.logger import setup_logger


def _engine():
    setup_logger("INFO")
    cfg = Config.load(None)
    cfg.symbols = ["BNBUSDT"]
    cfg.mode = "paper"
    cfg.min_confidence = 0.0
    cfg.cooldown_per_symbol_seconds = 0
    cfg.signal_expiry_seconds = 86400
    cfg.state_file = "/tmp/state.json"
    cfg.crypto_universe_online = False
    # Reset state on cold start? keep /tmp; but starting balance is 10k in config.
    engine = build_engine(cfg, reset_state=False)
    # Ensure balance starts at 10k if state was fresh/empty
    if engine.portfolio.starting_balance != 10000.0 and len(engine.portfolio.trades) == 0 and len(engine.portfolio.positions) == 0:
        engine.portfolio.starting_balance = 10000.0
        engine.portfolio.cash = 10000.0
    return cfg, engine


def _json(start_response, status, payload):
    body = json.dumps(payload, default=str).encode()
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("Access-Control-Allow-Origin", "*"),
        ("Access-Control-Allow-Methods", "GET,POST,OPTIONS"),
        ("Access-Control-Allow-Headers", "Content-Type"),
    ])
    return [body]


def app(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/") or "/"

    if method == "OPTIONS":
        start_response("200 OK", [
            ("Access-Control-Allow-Origin", "*"),
            ("Access-Control-Allow-Methods", "GET,POST,OPTIONS"),
            ("Access-Control-Allow-Headers", "Content-Type"),
            ("Content-Length", "0"),
        ])
        return [b""]

    try:
        qs = parse_qs(environ.get('QUERY_STRING',''))
        cfg, engine = _engine()
        if qs.get('reset',['0'])[0] == '1':
            engine = build_engine(cfg, reset_state=True)
            snap = engine.snapshot(cfg.symbols[:8])
            snap["running"] = True
            snap["mode"] = "paper"
            snap["sources"] = ["stocktwits"]
            engine.persist()
            return _json(start_response, "200 OK", snap)

        if path.endswith("/signal") and method == "POST":
            length = int(environ.get("CONTENT_LENGTH") or 0)
            raw = environ.get("wsgi.input").read(length).decode("utf-8", errors="replace") if length else ""
            try:
                obj = json.loads(raw) if raw else {}
            except Exception:
                obj = {"text": raw}
            sig = parse_signal(str(obj.get("text", "")), source=str(obj.get("source", "dashboard")))
            if not sig:
                return _json(start_response, "200 OK", {"ok": False, "error": "Could not parse symbol + direction from signal."})
            engine.on_signal(sig)
            engine.persist()
            return _json(start_response, "200 OK", {"ok": True, "signal": sig.to_dict()})

        # default: /api/state
        sources = [StockTwitsSignalSource(cfg.symbols, limit=40)]
        for s in sources:
            try:
                for sig in s.poll():
                    engine.on_signal(sig)
            except Exception:
                pass
        try:
            engine.update_positions()
            prices = engine.feed.get_prices(cfg.symbols)
            engine.portfolio.record_equity(prices)
        except Exception:
            pass
        snap = engine.snapshot(cfg.symbols[:8])
        snap["running"] = True
        snap["mode"] = "paper"
        snap["sources"] = ["stocktwits"]
        engine.persist()
        return _json(start_response, "200 OK", snap)
    except Exception as e:
        return _json(start_response, "500 Internal Server Error", {"error": str(e)})
