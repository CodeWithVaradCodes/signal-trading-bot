"""Signal source interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from bot.models import Signal


class SignalSource(ABC):
    name = "base"

    @abstractmethod
    def poll(self) -> List[Signal]:
        """Return new signals since the previous poll (may be empty)."""

    def close(self) -> None:
        """Optional cleanup hook."""
