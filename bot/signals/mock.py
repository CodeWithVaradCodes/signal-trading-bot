"""Mock signal generator for demos and testing.

Signals are synthetic, but every fill and P&L check uses real live prices from
the PriceFeed, so the simulation exercises the full execution path.
"""

from __future__ import annotations

import random
import time
from typing import List, Optional

from bot.models import Direction, Signal
from bot.signals.base import SignalSource
from bot.utils.logger import get_logger

log = get_logger("bot.signals.mock")


class MockSignalSource(SignalSource):
    name = "mock"

    def __init__(self, symbols: List[str], interval: float = 20.0, seed: Optional[int] = None) -> None:
        self.symbols = symbols or ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
        self.interval = interval
        self.rng = random.Random(seed)
        self._last = 0.0

    def poll(self) -> List[Signal]:
        now = time.time()
        if now - self._last < self.interval:
            return []
        self._last = now

        symbol = self.rng.choice(self.symbols)
        direction = self.rng.choice([Direction.LONG, Direction.SHORT])
        lev = self.rng.choice([1, 1, 2, 3, 5])
        # No prices in the signal: the engine opens at the real current price.
        text = f"${symbol.replace('USDT', '')} {direction.value.lower()}  {lev}x (mock signal)"
        log.info("Mock signal: %s", text)
        return [Signal(
            symbol=symbol,
            direction=direction,
            raw_text=text,
            source="mock",
            author="mock-generator",
            leverage=lev,
            confidence=0.7,
        )]
