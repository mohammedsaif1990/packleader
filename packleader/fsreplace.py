"""Replace a file, trying again when Windows refuses it for a moment (BL-122)."""

from __future__ import annotations

import os
import time

TRIES = 6
PAUSE_S = 0.05


def replace(src, dst) -> None:
    """Run `os.replace(src, dst)`; on `PermissionError` wait and try again.

    Another program (a scanner, an indexer) can hold the destination for a
    moment on Windows. After `TRIES` calls the last `PermissionError` is
    raised. Any other `OSError` is raised at once.
    """
    for attempt in range(TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == TRIES - 1:
                raise
            time.sleep(PAUSE_S)
