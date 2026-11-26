"""One JSON-lines log file per game and seat, for debugging and for turning real
games into test cases. Logging must never break a decision, so every write is
best-effort."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from . import config


class GameLog:
    def __init__(self, session_id: str | None, seat: int | None, log_dir: str | None = None) -> None:
        safe_session = re.sub(r"[^A-Za-z0-9_-]", "_", str(session_id or "unknown"))[:80]
        self.path = Path(log_dir or config.LOG_DIR) / f"{safe_session}-seat{seat}.jsonl"

    def write(self, kind: str, **payload: Any) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            record = {"t": round(time.time(), 3), "kind": kind, **payload}
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, default=str, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001 - logging is best-effort
            pass


class NullLog:
    """Used by the simulator when logging is turned off."""

    path = None

    def write(self, kind: str, **payload: Any) -> None:
        pass
