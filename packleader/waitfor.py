"""Wait until a process exits or a file appears (BL-87a)."""

from __future__ import annotations

import os
import sys
import time

from . import jobs


def _default_out(message):
    print(message, flush=True)


def _default_err(message):
    print(message, file=sys.stderr, flush=True)


def run(pid=None, path=None, poll_s=5.0, timeout_min=None, alive=jobs.pid_alive,
        exists=os.path.exists, sleep=time.sleep, clock=time.monotonic, out=None, err=None):
    """Block until a process exits or a file appears; return an int exit code."""
    if out is None:
        out = _default_out
    if err is None:
        err = _default_err
    if (pid is None) == (path is None):
        return 2
    if pid is not None:
        what = "PID %d" % pid
    else:
        what = "FILE %s" % path
    start = clock()
    first = True
    while True:
        if pid is not None:
            done = not alive(pid)
        else:
            done = exists(path)
        if done:
            if pid is not None:
                if first:
                    err("pl waitfor: PID %d was not running when the wait started; a command that puts its job in the background exits at once, so wait on the job's own PID or on a file the job writes" % pid)
                out("PID %d ended" % pid)
            else:
                out("FILE %s appeared" % path)
            return 0
        if timeout_min is not None and clock() - start >= timeout_min * 60:
            out("TIMEOUT after %g min waiting for %s" % (timeout_min, what))
            return 3
        sleep(poll_s)
        first = False
