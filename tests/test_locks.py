"""Locks (B2 item A4, test T7)."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import locks


class LocksTest(unittest.TestCase):
    def test_b2_t7_acquire_release_and_gates(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-locks-t7-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                first = locks.acquire("heavy-gate")
                try:
                    with self.assertRaises(locks.LockBusy):
                        locks.acquire("heavy-gate")
                finally:
                    first.release()
                second = locks.acquire("heavy-gate")
                second.release()

                proc = subprocess.Popen([sys.executable, "-c", "pass"])
                proc.wait()
                dead_path = Path(tmp) / "dead.lock"
                dead_path.write_text(
                    json.dumps({"pid": proc.pid, "started": time.time()}),
                    encoding="utf-8",
                )
                replaced = locks.acquire("dead")
                self.assertEqual(replaced.pid, os.getpid())
                replaced.release()

                stale = Path(tmp) / "stale.lock"
                stale.write_bytes(b"not json")
                os.utime(stale, (time.time() - 10, time.time() - 10))
                claimed = locks.acquire("stale")
                claimed.release()

                fresh = Path(tmp) / "fresh.lock"
                fresh.write_bytes(b"not json")
                with self.assertRaises(locks.LockBusy):
                    locks.acquire("fresh")
                fresh.unlink()

                held = locks.acquire("mine")
                live_pid = os.getppid()
                (Path(tmp) / "mine.lock").write_text(
                    json.dumps({"pid": live_pid, "started": time.time()}),
                    encoding="utf-8",
                )
                held.release()
                self.assertTrue((Path(tmp) / "mine.lock").exists())
                (Path(tmp) / "mine.lock").unlink()

                with tempfile.TemporaryDirectory(
                    prefix="pl-test-wt-"
                ) as wt:
                    impl = locks.implementer_lock(wt)
                    try:
                        with self.assertRaises(locks.LockBusy) as raised:
                            locks.gate_lock(wt)
                        self.assertIn(
                            "implementer running in this worktree",
                            str(raised.exception),
                        )
                        with self.assertRaises(locks.LockBusy):
                            locks.implementer_lock(wt)
                    finally:
                        impl.release()

                    gate = locks.gate_lock(wt)
                    try:
                        with self.assertRaises(locks.LockBusy) as raised:
                            locks.implementer_lock(wt)
                        self.assertIn(
                            "gate running in this worktree",
                            str(raised.exception),
                        )
                    finally:
                        gate.release()

                real_open = locks.os.open
                calls = {"n": 0}

                def _race(path, *args, **kwargs):
                    calls["n"] += 1
                    if calls["n"] == 2:
                        raise FileExistsError("race")
                    return real_open(path, *args, **kwargs)

                ghost = Path(tmp) / "ghost.lock"
                ghost.write_bytes(b"not json")
                os.utime(ghost, (time.time() - 10, time.time() - 10))
                with mock.patch.object(locks.os, "open", side_effect=_race):
                    with self.assertRaises(locks.LockBusy):
                        locks.acquire("ghost")


if __name__ == "__main__":
    unittest.main()
