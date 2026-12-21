"""Optional real signals from public crypto subreddits.

Reddit blocks many datacenter IPs; failures are silent and the source simply
contributes nothing. StockTwits and the technical source are the reliable ones.
"""

from __future__ import annotations

from typing import List

import requests

from bot.models import Signal
from bot.signals.base import SignalSource
from bot.signals.parser import parse_signal
from bot.utils.logger import get_logger

log = get_logger("bot.signals.reddit")


class RedditSignalSource(SignalSource):
    name = "reddit"

    def __init__(self, subreddits: List[str] = None, limit: int = 100) -> None:
        self.subreddits = subreddits or ["CryptoCurrency", "Bitcoin", "ethtrader", "solana"]
        self.limit = limit
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "signal-trading-bot/1.0 (paper trading research)"})
        self._seen: set[str] = set()

    def poll(self) -> List[Signal]:
        out: List[Signal] = []
        for sub in self.subreddits:
            try:
                r = self.session.get(
                    f"https://www.reddit.com/r/{sub}/new.json",
                    params={"limit": self.limit}, timeout=8,
                )
                if r.status_code != 200:
                    log.debug("Reddit r/%s returned %s", sub, r.status_code)
                    continue
                posts = [c.get("data", {}) for c in r.json().get("data", {}).get("children", [])]
            except Exception as exc:
                log.debug("Reddit r/%s failed: %s", sub, exc)
                continue

            for post in posts:
                pid = post.get("id")
                if not pid or pid in self._seen:
                    continue
                self._seen.add(pid)
                text = f"{post.get('title', '')} {post.get('selftext', '')}"
                sig = parse_signal(text, source=f"reddit:{sub}", url=post.get("permalink"))
                if sig:
                    out.append(sig)
        if out:
            log.info("Reddit source: %d signal(s)", len(out))
        return out
