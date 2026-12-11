"""state/status.json: the last status of the node, for local tools (ADR 0025).

Written at each status round, whether the Core got it or not: what was sent
(or would have been), whether the Core was reached and when it last was.
Written to a temporary file then put in place, so that a reader never sees
half a file. On Windows the replace fails while a reader holds the file:
tried again a few times; a failure is only logged, never fatal.
"""

import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

FILE_NAME = "status.json"
ATTEMPTS = 3
RETRY_PAUSE_S = 0.1


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class StatusFile:
    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / FILE_NAME
        self._error: str | None = None

    def write(self, status: dict[str, Any], core_reached: bool, last_contact: str | None) -> bool:
        """True if the file was written."""
        document = {
            "written_at": now_iso(),
            "core_reached": core_reached,
            "last_contact": last_contact,
            "status": status,
        }
        temporary = self.path.with_name(FILE_NAME + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(document, indent=1, default=str), encoding="utf-8")
            for attempt in range(ATTEMPTS):
                try:
                    os.replace(temporary, self.path)
                    break
                except PermissionError:  # Windows: a reader holds the file
                    if attempt == ATTEMPTS - 1:
                        raise
                    time.sleep(RETRY_PAUSE_S)
        except OSError as exc:
            if str(exc) != self._error:  # log each new problem once
                log.warning("%s not written: %s", self.path, exc)
            self._error = str(exc)
            return False
        self._error = None
        return True
