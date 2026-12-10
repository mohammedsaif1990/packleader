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

from packleader import jobs, locks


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
                calls = {}

                def _race(path, *args, **kwargs):
                    if str(path).endswith("ghost.lock"):
                        calls[str(path)] = calls.get(str(path), 0) + 1
                        if calls[str(path)] == 2:
                            raise FileExistsError("race")
                    return real_open(path, *args, **kwargs)

                ghost = Path(tmp) / "ghost.lock"
                ghost.write_bytes(b"not json")
                os.utime(ghost, (time.time() - 10, time.time() - 10))
                with mock.patch.object(locks.os, "open", side_effect=_race):
                    with self.assertRaises(locks.LockBusy):
                        locks.acquire("ghost")


class B2T13TakeoverGuardTest(unittest.TestCase):
    def test_b2_t13_guard_peer_missing(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-b2t13-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                proc = subprocess.Popen([sys.executable, "-c", "pass"])
                proc.wait()
                dead_pid = proc.pid

                young_lock = Path(tmp) / "b2t13young.lock"
                young_lock.write_text(
                    json.dumps({"pid": dead_pid, "started": time.time()}),
                    encoding="utf-8",
                )
                young_take = Path(tmp) / "b2t13young.lock.take"
                young_take.write_bytes(b"guard")
                with self.assertRaises(locks.LockBusy):
                    locks.acquire("b2t13young")
                self.assertTrue(young_take.exists())
                young_take.unlink()
                young_lock.unlink()

                old_lock = Path(tmp) / "b2t13old.lock"
                old_lock.write_text(
                    json.dumps({"pid": dead_pid, "started": time.time()}),
                    encoding="utf-8",
                )
                old_take = Path(tmp) / "b2t13old.lock.take"
                old_take.write_bytes(b"guard")
                old_time = time.time() - 15
                os.utime(old_take, (old_time, old_time))
                taken = locks.acquire("b2t13old")
                self.assertEqual(taken.pid, os.getpid())
                self.assertFalse(old_take.exists())
                taken.release()

                re_lock = Path(tmp) / "b2t13reread.lock"
                re_lock.write_text(
                    json.dumps({"pid": dead_pid, "started": time.time()}),
                    encoding="utf-8",
                )
                with mock.patch.object(
                    locks, "_read_entry",
                    side_effect=[("pid", dead_pid, None), ("pid", os.getpid(), None)],
                ):
                    with self.assertRaises(locks.LockBusy):
                        locks.acquire("b2t13reread")
                self.assertTrue(re_lock.exists())
                re_lock.unlink()
                re_take = Path(tmp) / "b2t13reread.lock.take"
                if re_take.exists():
                    re_take.unlink()

                with tempfile.TemporaryDirectory(prefix="pl-test-wt-b2t13-") as wt:
                    key = locks.worktree_key(wt)
                    impl_lock = Path(tmp) / ("implementer-%s.lock" % key)
                    impl_lock.write_bytes(b"not json")
                    with self.assertRaises(locks.LockBusy):
                        locks.gate_lock(wt)
                    impl_lock.unlink()

                with tempfile.TemporaryDirectory(prefix="pl-test-wt-b2t13b-") as wt:
                    key = locks.worktree_key(wt)
                    with mock.patch.object(
                        locks, "_held_by_live", side_effect=[False, True]
                    ):
                        with self.assertRaises(locks.LockBusy):
                            locks.gate_lock(wt)
                    self.assertFalse(
                        (Path(tmp) / ("gate-%s.lock" % key)).exists()
                    )

                with mock.patch.object(
                    locks.os, "open", side_effect=FileExistsError("race")
                ):
                    with self.assertRaises(locks.LockBusy):
                        locks.acquire("b2t13miss")


class Bl20LocksTest(unittest.TestCase):
    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t6_lock_reused_pid_is_stale(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl20-t6-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                t = jobs.process_start_time(os.getpid())
                now = time.time()
                path = Path(tmp) / "bl20t6.lock"
                path.write_text(
                    json.dumps(
                        {
                            "pid": os.getpid(),
                            "ctime": t - 1000.0,
                            "started": time.time(),
                        }
                    ),
                    encoding="utf-8",
                )
                os.utime(path, (now - 60, now - 60))
                lock = locks.acquire("bl20t6", pid=os.getpid())
                self.assertEqual(lock.pid, os.getpid())
                lock.release()

    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t7_lock_records_ctime(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl20-t7-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                lock = locks.acquire("bl20t7")
                try:
                    payload = json.loads(
                        (Path(tmp) / "bl20t7.lock").read_text(
                            encoding="utf-8"
                        )
                    )
                    self.assertIn("ctime", payload)
                    self.assertLessEqual(
                        abs(
                            payload["ctime"]
                            - jobs.process_start_time(os.getpid())
                        ),
                        1.0,
                    )
                finally:
                    lock.release()

    def test_bl20_t8_old_lock_guard(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl20-t8-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                (Path(tmp) / "bl20t8.lock").write_text(
                    json.dumps(
                        {"pid": os.getpid(), "started": time.time()}
                    ),
                    encoding="utf-8",
                )
                with self.assertRaises(locks.LockBusy):
                    locks.acquire("bl20t8")


class Bl22aStealTest(unittest.TestCase):
    def test_bl22a_t1_fresh_guard_not_stolen(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl22a-t1-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                proc = subprocess.Popen([sys.executable, "-c", "pass"])
                proc.wait()
                dead_pid = proc.pid
                (Path(tmp) / "bl22a_t1.lock").write_text(
                    json.dumps({"pid": dead_pid}),
                    encoding="utf-8",
                )
                take = Path(tmp) / "bl22a_t1.lock.take"
                take.write_bytes(b"guard")
                old = time.time() - 60
                os.utime(take, (old, old))
                target = str(take)
                real_unlink = locks.os.unlink
                real_rename = locks.os.rename
                swapped = {"done": False}

                def _swap_fresh():
                    take.write_bytes(b"guard")
                    now = time.time()
                    os.utime(take, (now, now))

                def _unlink(p, *args, **kwargs):
                    if not swapped["done"] and str(p) == target:
                        swapped["done"] = True
                        _swap_fresh()
                    return real_unlink(p, *args, **kwargs)

                def _rename(s, d, *args, **kwargs):
                    if not swapped["done"] and str(s) == target:
                        swapped["done"] = True
                        _swap_fresh()
                    return real_rename(s, d, *args, **kwargs)

                with mock.patch.object(locks.os, "unlink", side_effect=_unlink):
                    with mock.patch.object(locks.os, "rename", side_effect=_rename):
                        with self.assertRaises(locks.LockBusy):
                            locks.acquire("bl22a_t1")
                self.assertTrue(take.exists())

    def test_bl22a_t2_fresh_lock_not_stolen(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl22a-t2-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                proc = subprocess.Popen([sys.executable, "-c", "pass"])
                proc.wait()
                dead_pid = proc.pid
                lock_path = Path(tmp) / "bl22a_t2.lock"
                lock_path.write_text(
                    json.dumps({"pid": dead_pid}),
                    encoding="utf-8",
                )
                target = str(lock_path)
                real_unlink = locks.os.unlink
                real_rename = locks.os.rename
                swapped = {"done": False}

                def _swap_fresh():
                    lock_path.write_text(
                        json.dumps(
                            {
                                "pid": os.getpid(),
                                "started": time.time(),
                            }
                        ),
                        encoding="utf-8",
                    )

                def _unlink(p, *args, **kwargs):
                    if not swapped["done"] and str(p) == target:
                        swapped["done"] = True
                        _swap_fresh()
                    return real_unlink(p, *args, **kwargs)

                def _rename(s, d, *args, **kwargs):
                    if not swapped["done"] and str(s) == target:
                        swapped["done"] = True
                        _swap_fresh()
                    return real_rename(s, d, *args, **kwargs)

                with mock.patch.object(locks.os, "unlink", side_effect=_unlink):
                    with mock.patch.object(locks.os, "rename", side_effect=_rename):
                        with self.assertRaises(locks.LockBusy):
                            locks.acquire("bl22a_t2")
                payload = json.loads(lock_path.read_text(encoding="utf-8"))
                self.assertEqual(payload.get("pid"), os.getpid())

    def test_bl22a_t3_plain_stale_guard(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl22a-t3-") as tmp:
            with mock.patch.dict(os.environ, {"PACKLEADER_LOCK_DIR": tmp}):
                proc = subprocess.Popen([sys.executable, "-c", "pass"])
                proc.wait()
                dead_pid = proc.pid
                (Path(tmp) / "bl22a_t3.lock").write_text(
                    json.dumps({"pid": dead_pid}),
                    encoding="utf-8",
                )
                take = Path(tmp) / "bl22a_t3.lock.take"
                take.write_bytes(b"guard")
                old = time.time() - 60
                os.utime(take, (old, old))
                lock = locks.acquire("bl22a_t3")
                try:
                    self.assertEqual(lock.pid, os.getpid())
                finally:
                    lock.release()
                leftovers = [
                    p.name
                    for p in Path(tmp).iterdir()
                    if ".tomb." in p.name
                ]
                self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
