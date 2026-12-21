"""Local JSONL signal feed — paste signals from any platform.

Each line in data/signals.jsonl is either:
    {"text": "$SOL long entry 150 sl 140 tp 180", "source": "telegram", "author": "alice"}
or a plain-text line:
    BTC long @ 42000 SL 41000 TP 45000
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List

from bot.models import Signal
from bot.signals.base import SignalSource
from bot.signals.parser import parse_signal
from bot.utils.logger import get_logger

log = get_logger("bot.signals.feed")


class FileSignalSource(SignalSource):
    name = "file"

    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text(
                "# Paste one signal per line. JSON or plain text.\n"
                '# Example: {"text": "$SOL long entry 150 sl 140 tp 180 200", "source": "manual", "author": "you"}\n',
                encoding="utf-8",
            )
        # Read the whole file on startup; the engine de-duplicates by signal id
        # and rejects expired signals, so restarts are safe.
        self._offset = 0
        log.info("File feed watching %s", self.path)

    def poll(self) -> List[Signal]:
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self._offset:  # file was rotated/truncated
            self._offset = 0
        if size == self._offset:
            return []

        with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
            fh.seek(self._offset)
            new_data = fh.read()
        self._offset = size

        signals: List[Signal] = []
        for line in new_data.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            source, author, url, text = "file", None, None, line
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("Skipping malformed JSON line: %s", line[:120])
                    continue
                text = str(obj.get("text", ""))
                source = str(obj.get("source", "file"))
                author = obj.get("author")
                url = obj.get("url")
            parsed = parse_signal(text, source=source, author=author, url=url)
            if parsed:
                signals.append(parsed)
        return signals
