"""X.com (Twitter) API v2 signal source.

Polls the recent-search endpoint with a bearer token. The free tier allows a
limited number of recent-search requests per month; raise --poll if you hit 429.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

import requests

from bot.models import Signal
from bot.signals.base import SignalSource
from bot.signals.parser import parse_signal
from bot.utils.logger import get_logger

log = get_logger("bot.signals.x")

_API = "https://api.twitter.com/2/tweets/search/recent"


class XSignalSource(SignalSource):
    name = "x"

    def __init__(
        self,
        bearer_token: Optional[str] = None,
        query: Optional[str] = None,
        max_results: int = 50,
        timeout: float = 10.0,
    ) -> None:
        self.token = bearer_token or os.getenv("X_BEARER_TOKEN", "")
        self.query = query or os.getenv("X_QUERY") or \
            "(BTC OR ETH OR SOL) (long OR short OR buy OR sell) -is:retweet lang:en"
        self.max_results = max(10, min(100, max_results))
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {self.token}"})
        self._last_id: Optional[str] = None

    def poll(self) -> List[Signal]:
        if not self.token:
            log.warning("X_BEARER_TOKEN not set — skipping X source. Set it in the environment.")
            return []

        params: Dict[str, Any] = {
            "query": self.query,
            "max_results": self.max_results,
            "tweet.fields": "created_at,author_id,entities",
            "sort_order": "relevancy",
        }
        if self._last_id:
            params["since_id"] = self._last_id

        try:
            r = self.session.get(_API, params=params, timeout=self.timeout)
            if r.status_code == 429:
                reset = r.headers.get("x-rate-limit-reset")
                wait = max(60, int(reset) - int(time.time())) if reset else 60
                log.warning("X rate limited; waiting suggested %ss (poll interval still controls retries).", wait)
                return []
            r.raise_for_status()
            payload = r.json()
        except Exception as exc:
            log.warning("X search failed: %s", exc)
            return []

        tweets = payload.get("data") or []
        if tweets:
            newest = max(tweets, key=lambda t: t.get("id", ""))
            self._last_id = newest.get("id", self._last_id)

        signals: List[Signal] = []
        for tweet in tweets:
            text = tweet.get("text", "")
            parsed = parse_signal(
                text,
                source="x",
                author=tweet.get("author_id"),
                url=f"https://x.com/i/status/{tweet.get('id')}",
            )
            if parsed:
                signals.append(parsed)
        log.info("X source: %d tweet(s), %d parsed signal(s)", len(tweets), len(signals))
        return signals
