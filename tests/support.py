"""Retrying temp-dir helper for tests that start jobs (BL-26)."""

import contextlib
import os
import shutil
import stat
import sys
import tempfile
import time


def _force(func, p, exc):
    try:
        os.chmod(p, stat.S_IWRITE)
    except OSError:
        return
    try:
        func(p)
    except OSError:
        pass


@contextlib.contextmanager
def temp_dir(prefix="pl-test-", tries=40, delay=0.25):
    path = tempfile.mkdtemp(prefix=prefix)
    try:
        yield path
    finally:
        for _ in range(tries):
            shutil.rmtree(path, onexc=_force)
            if not os.path.exists(path):
                break
            time.sleep(delay)
        if os.path.exists(path):
            print("packleader tests: could not remove %s" % path, file=sys.stderr)
