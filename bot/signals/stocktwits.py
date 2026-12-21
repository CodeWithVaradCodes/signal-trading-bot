"""Real trader signals from StockTwits public streams (no API key).

StockTwits exposes crypto symbol streams publicly, including post bodies and
bullish/bearish sentiment. Only crypto posts are kept.
"""

from __future__ import annotations

from typing import List, Optional, Set

import requests

from bot.market.data import split_symbol
from bot.models import Direction, Signal
from bot.signals.base import SignalSource
from bot.signals.parser import parse_signal
from bot.utils.logger import get_logger

log = get_logger("bot.signals.stocktwits")

_API = "https://api.stocktwits.com/api/2/streams/symbol/{symbol}.X.json"
_TRENDING = "https://api.stocktwits.com/api/2/streams/trending.json"


class StockTwitsSignalSource(SignalSource):
    name = "stocktwits"

    def __init__(self, symbols: List[str], limit: int = 40, timeout: float = 8.0, include_trending: bool = True) -> None:
        self.symbols = symbols
        self.limit = limit
        self.timeout = timeout
        self.include_trending = include_trending
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "signal-trading-bot/1.0"})
        self._seen: Set[int] = set()

    def poll(self) -> List[Signal]:
        out: List[Signal] = []
        streams = [(f"symbol:{split_symbol(pair)[0]}", _API.format(symbol=split_symbol(pair)[0])) for pair in self.symbols]
        if self.include_trending:
            streams.append(("trending", _TRENDING))
        for label, url in streams:
            try:
                r = self.session.get(url, params={"limit": self.limit}, timeout=self.timeout)
                r.raise_for_status()
                messages = r.json().get("messages", [])
            except Exception as exc:
                log.debug("StockTwits %s failed: %s", label, exc)
                continue

            for msg in messages:
                mid = msg.get("id")
                if not mid or mid in self._seen:
                    continue
                self._seen.add(mid)
                body = str(msg.get("body", ""))
                if not body:
                    continue
                sentiment = (msg.get("sentiment") or {}).get("basic")
                if sentiment not in ("Bullish", "Bearish"):
                    sentiment = None

                # Keep only posts that actually mention one of our crypto assets.
                upper = body.upper()
                mentioned = [p for p in self.symbols if split_symbol(p)[0] in upper or f"${split_symbol(p)[0]}.X" in upper]
                if not mentioned:
                    # Fallback: infer from stream symbol for symbol streams.
                    if label.startswith("symbol:"):
                        base = label.split(":", 1)[1]
                        mentioned = [p for p in self.symbols if split_symbol(p)[0] == base]
                if not mentioned:
                    continue
                target = mentioned[0]

                sig: Optional[Signal] = parse_signal(
                    body, source="stocktwits",
                    author=(msg.get("user") or {}).get("username"),
                    url=msg.get("source", {}).get("url") if isinstance(msg.get("source"), dict) else None,
                )
                stable_id = f"sig_tw_{mid}"
                if sig:
                    sig.id = stable_id
                    sig.symbol = target
                    sig.timestamp = __import__("datetime").datetime.fromisoformat(
                        msg["created_at"].replace("Z", "+00:00")
                    )
                    if sentiment == "Bullish":
                        sig.direction = Direction.LONG
                        sig.confidence = max(sig.confidence, 0.68)
                    elif sentiment == "Bearish":
                        sig.direction = Direction.SHORT
                        sig.confidence = max(sig.confidence, 0.68)
                    out.append(sig)
                elif sentiment:
                    # No price labels but a clear stance from a real trader.
                    out.append(Signal(
                        id=stable_id,
                        symbol=target,
                        direction=Direction.LONG if sentiment == "Bullish" else Direction.SHORT,
                        raw_text=f"[{sentiment}] {body}",
                        source="stocktwits",
                        author=(msg.get("user") or {}).get("username"),
                        confidence=0.62,
                    ))
        if out:
            log.info("StockTwits source: %d real signal(s)", len(out))
        return out
