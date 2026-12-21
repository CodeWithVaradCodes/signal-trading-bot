"""Logging setup."""

from __future__ import annotations

import logging
import sys
from typing import Optional

_COLORS = {
    "DEBUG": "\033[36m",
    "INFO": "\033[32m",
    "WARNING": "\033[33m",
    "ERROR": "\033[31m",
    "CRITICAL": "\033[35m",
}
_RESET = "\033[0m"


class _ConsoleFormatter(logging.Formatter):
    def __init__(self, color: bool = True) -> None:
        super().__init__("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%H:%M:%S")
        self.color = color and sys.stdout.isatty()

    def format(self, record: logging.LogRecord) -> str:
        msg = super().format(record)
        if self.color:
            return f"{_COLORS.get(record.levelname, '')}{msg}{_RESET}"
        return msg


def setup_logger(level: str = "INFO", name: str = "bot") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_ConsoleFormatter())
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(name: Optional[str] = None) -> logging.Logger:
    return logging.getLogger(name or "bot")
