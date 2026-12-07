"""Retrying temp-dir helper for tests that start jobs (BL-26)."""

import contextlib
import os
import shutil
import sys
import tempfile
import time


@contextlib.contextmanager
def temp_dir(prefix="pl-test-", tries=40, delay=0.25):
    path = tempfile.mkdtemp(prefix=prefix)
    try:
        yield path
    finally:
        for _ in range(tries):
            shutil.rmtree(path, ignore_errors=True)
            if not os.path.exists(path):
                break
            time.sleep(delay)
        if os.path.exists(path):
            print("packleader tests: could not remove %s" % path, file=sys.stderr)
