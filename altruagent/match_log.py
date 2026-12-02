"""Local JSON Lines transcript for one self-hosted match seat."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Callable


class MatchLog:
    def __init__(self, match_id: str, seat_id: str, warn: Callable[[str], None]) -> None:
        match_name = re.sub(r"[^a-zA-Z0-9_-]", "_", match_id)[:80]
        seat_name = re.sub(r"[^a-zA-Z0-9_-]", "_", seat_id)[:80]
        self.path = Path("logs/matches") / f"{match_name}-seat-{seat_name}.jsonl"
        self._warn = warn
        self._warned = False

    def write(self, event: str, **data: object) -> None:
        try:
            line = json.dumps({"t": time.time(), "event": event, **data}, default=str, ensure_ascii=False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            if not self._warned:
                self._warned = True
                self._warn(f"couldn't write the match log at {self.path} ({exc})")
