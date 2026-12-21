"""Atomic JSON state persistence."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict


class StateStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)

    def load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return {}

    def save(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), prefix=".state-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, default=str)
                fh.flush()
                os.fsync(fh.fileno())
            last_err = None
            for _ in range(8):
                try:
                    os.replace(tmp_name, self.path)
                    last_err = None
                    break
                except PermissionError as e:
                    last_err = e
                    time.sleep(0.1)
            if last_err:
                # fallback: direct write (non-atomic but better than crashing)
                with open(self.path, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, default=str)
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
