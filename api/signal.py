import json
import os
import sys
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bot.config import Config
from bot.main import build_engine
from bot.signals.parser import parse_signal
from bot.utils.logger import setup_logger


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            setup_logger("INFO")
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
            try:
                obj = json.loads(raw) if raw else {}
            except Exception:
                obj = {"text": raw}
            text = str(obj.get("text", ""))
            source = str(obj.get("source", "dashboard"))
            cfg = Config.load(None)
            cfg.symbols = ["BNBUSDT"]
            cfg.mode = "paper"
            cfg.state_file = "/tmp/state.json"
            cfg.crypto_universe_online = False
            engine = build_engine(cfg, reset_state=False)
            sig = parse_signal(text, source=source)
            if not sig:
                body = json.dumps({"ok": False, "error": "Could not parse symbol + direction from signal."}).encode()
            else:
                engine.on_signal(sig)
                engine.persist()
                body = json.dumps({"ok": True, "signal": sig.to_dict()}, default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            body = json.dumps({"ok": False, "error": str(e)}).encode()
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
