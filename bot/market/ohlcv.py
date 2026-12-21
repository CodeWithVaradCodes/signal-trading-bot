"""Public OHLCV candles with provider fallback (no API keys).

Binance is used where reachable; Kraken and Coinbase cover restricted regions.
"""

from __future__ import annotations

from typing import Dict, List, Optional

import requests

from bot.market.data import split_symbol
from bot.utils.logger import get_logger

log = get_logger("bot.market.ohlcv")

_KRAKEN_INTERVAL = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}
_COINBASE_GRAN = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}


class OHLCVUnavailable(Exception):
    pass


def _kraken(symbol: str, interval: str, limit: int, timeout: float) -> List[Dict]:
    base, quote = split_symbol(symbol)
    pair = ("XBT" if base == "BTC" else base) + ("USD" if quote == "USDT" else quote)
    r = requests.get(
        "https://api.kraken.com/0/public/OHLC",
        params={"pair": pair, "interval": _KRAKEN_INTERVAL.get(interval, 60)},
        headers={"User-Agent": "signal-trading-bot/1.0"}, timeout=timeout,
    )
    r.raise_for_status()
    data = r.json()
    if data.get("error"):
        raise ValueError(str(data["error"]))
    key = next(iter(data["result"]))
    rows = data["result"][key]
    return [{"time": int(x[0]), "open": float(x[1]), "high": float(x[2]),
             "low": float(x[3]), "close": float(x[4]), "volume": float(x[6])}
            for x in rows[-limit:]]


def _coinbase(symbol: str, interval: str, limit: int, timeout: float) -> List[Dict]:
    base, _ = split_symbol(symbol)
    r = requests.get(
        f"https://api.exchange.coinbase.com/products/{base}-USD/candles",
        params={"granularity": _COINBASE_GRAN.get(interval, 3600)},
        headers={"User-Agent": "signal-trading-bot/1.0"}, timeout=timeout,
    )
    r.raise_for_status()
    rows = r.json()
    if not isinstance(rows, list) or not rows:
        raise ValueError("no candles")
    # Coinbase returns [time, low, high, open, close, volume], newest first.
    out = [{"time": int(x[0]), "low": float(x[1]), "high": float(x[2]),
            "open": float(x[3]), "close": float(x[4]), "volume": float(x[5])}
           for x in rows[:limit]]
    return sorted(out, key=lambda x: x["time"])


def _binance(symbol: str, interval: str, limit: int, timeout: float) -> List[Dict]:
    from bot.market.data import normalize_symbol
    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": normalize_symbol(symbol), "interval": interval, "limit": min(limit, 1000)},
        headers={"User-Agent": "signal-trading-bot/1.0"}, timeout=timeout,
    )
    r.raise_for_status()
    return [{"time": int(x[0]) // 1000, "open": float(x[1]), "high": float(x[2]),
             "low": float(x[3]), "close": float(x[4]), "volume": float(x[5])}
            for x in r.json()]


def fetch_ohlcv(symbol: str, interval: str = "1h", limit: int = 300, timeout: float = 8.0) -> List[Dict]:
    """Return candles ascending by time, trying Binance -> Kraken -> Coinbase."""
    errors = []
    for name, fn in (("Binance", _binance), ("Kraken", _kraken), ("Coinbase", _coinbase)):
        try:
            rows = fn(symbol, interval, limit, timeout)
            if not rows:
                raise ValueError("empty")
            return sorted(rows, key=lambda x: x["time"])[-limit:]
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}")
    raise OHLCVUnavailable(f"no OHLCV for {symbol} ({', '.join(errors)})")
