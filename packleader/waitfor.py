"""Wait until a process exits, a file appears or a probe passes (BL-87a, BL-148g1)."""

from __future__ import annotations

import os
import sys
import time

from . import jobs, probe as probe_mod


def _default_out(message):
    print(message, flush=True)


def _default_err(message):
    print(message, file=sys.stderr, flush=True)


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def run(pid=None, path=None, poll_s=5.0, timeout_min=None, alive=jobs.pid_alive,
        exists=os.path.exists, sleep=time.sleep, clock=time.monotonic, out=None, err=None,
        probe=None, check=None, nonempty=False):
    """Block until a process exits, a file appears or a probe passes; return an int exit code."""
    if out is None:
        out = _default_out
    if err is None:
        err = _default_err
    if sum(x is not None for x in (pid, path, probe)) != 1:
        return 2
    if probe is not None:
        try:
            parsed = probe_mod.parse(probe)
        except probe_mod.ProbeError as exc:
            err("pl waitfor: %s" % exc)
            return 2
        if check is None:
            check = probe_mod.check
        what = "PROBE %s" % probe
    elif pid is not None:
        what = "PID %d" % pid
    else:
        what = "content in FILE %s" % path if nonempty else "FILE %s" % path
    start = clock()
    first = True
    detail = ""
    while True:
        if probe is not None:
            try:
                ok, detail = check(parsed)
            except probe_mod.ProbeError as exc:
                err("pl waitfor: %s" % exc)
                return 2
            if ok:
                out("PROBE %s passed (%s)" % (probe, detail))
                return 0
        else:
            if pid is not None:
                done = not alive(pid)
            else:
                done = exists(path) and (not nonempty or _size(path) > 0)
            if done:
                if pid is not None:
                    if first:
                        err("pl waitfor: PID %d was not running when the wait started; a command that puts its job in the background exits at once, so wait on the job's own PID or on a file the job writes" % pid)
                    out("PID %d ended" % pid)
                else:
                    if first and not nonempty and os.path.isfile(path) and _size(path) == 0:
                        err("pl waitfor: %s was already there and is empty; add --nonempty to wait until it holds something" % path)
                    out("FILE %s %s" % (path, "has content" if nonempty else "appeared"))
                return 0
        if timeout_min is not None and clock() - start >= timeout_min * 60:
            if probe is not None:
                out("TIMEOUT after %g min waiting for PROBE %s; last check: %s" % (timeout_min, probe, detail))
            else:
                out("TIMEOUT after %g min waiting for %s" % (timeout_min, what))
            return 3
        sleep(poll_s)
        first = False
