"""Configuration loading with JSON defaults and environment overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List


DEFAULTS: Dict[str, Any] = {
    "mode": "paper",
    "starting_balance": 10000.0,
    "quote_asset": "USDT",
    "risk_per_trade_pct": 1.0,
    "default_stop_pct": 2.0,
    "default_take_profit_pct": 4.0,
    "max_open_positions": 5,
    "max_exposure_pct": 50.0,
    "fee_pct": 0.04,
    "slippage_pct": 0.02,
    "min_confidence": 0.5,
    "poll_seconds": 30,
    "signal_expiry_seconds": 86400,
    "cooldown_per_symbol_seconds": 300,
    "symbols": [
        "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT",
        "ADAUSDT", "BNBUSDT", "AVAXUSDT", "LINKUSDT", "TONUSDT",
    ],
    "blacklist": [],
    "crypto_universe_online": True,
    "state_file": "data/state.json",
    "signal_file": "data/signals.jsonl",
    "x_query": "(BTC OR ETH OR SOL OR XRP OR DOGE) (long OR short OR buy OR sell) -is:retweet lang:en",
    "webhook_port": 8787,
    "log_level": "INFO",
    "live": {"allow_live_trading": False},
}


@dataclass
class Config:
    mode: str = "paper"
    starting_balance: float = 10000.0
    quote_asset: str = "USDT"
    risk_per_trade_pct: float = 1.0
    default_stop_pct: float = 2.0
    default_take_profit_pct: float = 4.0
    max_open_positions: int = 5
    max_exposure_pct: float = 50.0
    fee_pct: float = 0.04
    slippage_pct: float = 0.02
    min_confidence: float = 0.5
    poll_seconds: int = 30
    signal_expiry_seconds: int = 86400
    cooldown_per_symbol_seconds: int = 300
    symbols: List[str] = field(default_factory=lambda: list(DEFAULTS["symbols"]))
    blacklist: List[str] = field(default_factory=list)
    crypto_universe_online: bool = False
    state_file: str = "data/state.json"
    signal_file: str = "data/signals.jsonl"
    x_query: str = DEFAULTS["x_query"]
    webhook_port: int = 8787
    log_level: str = "INFO"
    live: Dict[str, bool] = field(default_factory=lambda: {"allow_live_trading": False})
    _source_path: str = ""

    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        data = dict(DEFAULTS)
        loaded_path = ""
        if path and Path(path).exists():
            with open(path, "r", encoding="utf-8") as fh:
                data.update(json.load(fh))
            loaded_path = path
        elif Path("config.json").exists():
            with open("config.json", "r", encoding="utf-8") as fh:
                data.update(json.load(fh))
            loaded_path = "config.json"

        # Environment overrides (secrets and a couple of conveniences).
        if os.getenv("X_QUERY"):
            data["x_query"] = os.environ["X_QUERY"]
        if os.getenv("POLL_SECONDS"):
            data["poll_seconds"] = int(os.environ["POLL_SECONDS"])

        cfg = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        cfg._source_path = loaded_path
        return cfg

    @property
    def quote(self) -> str:
        """Alias used by the engine/portfolio."""
        return self.quote_asset

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d.pop("_source_path", None)
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)
