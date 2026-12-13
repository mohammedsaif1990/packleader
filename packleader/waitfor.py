"""Wait until a process exits or a file appears (BL-87a)."""

from __future__ import annotations

import os
import time

from . import jobs


def _default_out(message):
    print(message, flush=True)


def run(pid=None, path=None, poll_s=5.0, timeout_min=None, alive=jobs.pid_alive,
        exists=os.path.exists, sleep=time.sleep, clock=time.monotonic, out=None):
    """Block until a process exits or a file appears; return an int exit code."""
    if out is None:
        out = _default_out
    if (pid is None) == (path is None):
        return 2
    if pid is not None:
        what = "PID %d" % pid
    else:
        what = "FILE %s" % path
    start = clock()
    while True:
        if pid is not None:
            done = not alive(pid)
        else:
            done = exists(path)
        if done:
            if pid is not None:
                out("PID %d ended" % pid)
            else:
                out("FILE %s appeared" % path)
            return 0
        if timeout_min is not None and clock() - start >= timeout_min * 60:
            out("TIMEOUT after %g min waiting for %s" % (timeout_min, what))
            return 3
        sleep(poll_s)
