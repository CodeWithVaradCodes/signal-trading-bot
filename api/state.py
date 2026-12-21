import json
import os
import sys
from http.server import BaseHTTPRequestHandler

# Ensure project root is importable on Vercel
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bot.config import Config
from bot.main import build_engine, build_sources
from bot.market.data import PriceFeed
from bot.signals.stocktwits import StockTwitsSignalSource
from bot.utils.logger import setup_logger


def _load_engine():
    setup_logger("INFO")
    cfg = Config.load(None)
    # Force BNB-only + stocktwits for Vercel deployment
    cfg.symbols = ["BNBUSDT"]
    cfg.mode = "paper"
    # Use /tmp for ephemeral state on Vercel
    cfg.state_file = "/tmp/state.json"
    cfg.crypto_universe_online = False
    engine = build_engine(cfg, reset_state=False)
    sources = [StockTwitsSignalSource(cfg.symbols, limit=40)]
    return cfg, engine, sources


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            cfg, engine, sources = _load_engine()
            # Poll sources (best-effort)
            for s in sources:
                try:
                    for sig in s.poll():
                        engine.on_signal(sig)
                except Exception:
                    pass
            # Update positions / record equity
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
            body = json.dumps(snap, default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            body = json.dumps({"error": str(e)}).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
