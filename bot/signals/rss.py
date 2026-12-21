"""Public RSS/news signal source (no API key).

Polls public RSS feeds and emits BNB-related signals from headlines.
"""

from __future__ import annotations

import email.utils
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Optional, Set

import requests

from bot.market.data import split_symbol
from bot.models import Direction, Signal
from bot.signals.base import SignalSource
from bot.utils.logger import get_logger

log = get_logger("bot.signals.rss")

_DEFAULT_FEEDS = [
    "https://cointelegraph.com/rss/tag/binance",
    "https://cryptonews.com/news/feed/",
]

_BULL = ("surge", "rally", "soar", "jump", "gain", "bull", "breakout", "record", "approve", "adoption", "up", "rise", "buy")
_BEAR = ("drop", "fall", "crash", "dump", "plunge", "bear", "hack", "ban", "lawsuit", "down", "sell", "fear", "liquidat")


def _parse_dt(text: str) -> datetime:
    if not text:
        return datetime.now(timezone.utc)
    try:
        return email.utils.parsedate_to_datetime(text).astimezone(timezone.utc)
    except Exception:
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


class RSSSignalSource(SignalSource):
    name = "rss"

    def __init__(self, symbols: List[str], feeds: Optional[List[str]] = None, timeout: float = 10.0) -> None:
        self.symbols = symbols
        self.feeds = feeds or list(_DEFAULT_FEEDS)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "signal-trading-bot/1.0"})
        self._seen: Set[str] = set()

    def poll(self) -> List[Signal]:
        out: List[Signal] = []
        for url in self.feeds:
            try:
                r = self.session.get(url, timeout=self.timeout)
                r.raise_for_status()
                root = ET.fromstring(r.content)
            except Exception as exc:
                log.debug("RSS %s failed: %s", url, exc)
                continue
            items = root.findall(".//item")
            for item in items:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                guid = (item.findtext("guid") or link or title).strip()
                pub = (item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or "").strip()
                if not title or guid in self._seen:
                    continue
                self._seen.add(guid)
                upper = title.upper()
                mentioned = [p for p in self.symbols if split_symbol(p)[0] in upper or p in upper]
                # also accept general crypto news for configured symbol as weak context
                if not mentioned:
                    if "BNB" in upper or "BINANCE" in upper:
                        mentioned = [p for p in self.symbols if split_symbol(p)[0] == "BNB"]
                if not mentioned:
                    continue
                low = title.lower()
                bull = sum(1 for w in _BULL if w in low)
                bear = sum(1 for w in _BEAR if w in low)
                if bull == bear:
                    continue
                direction = Direction.LONG if bull > bear else Direction.SHORT
                target = mentioned[0]
                out.append(Signal(
                    symbol=target,
                    direction=direction,
                    raw_text=f"[news] {title}",
                    source="rss",
                    author=url.split('/')[2],
                    url=link or None,
                    confidence=0.6,
                    timestamp=_parse_dt(pub),
                ))
        if out:
            log.info("RSS source: %d real signal(s)", len(out))
        return out
