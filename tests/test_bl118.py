"""BL-118: two judges at one commit take turns making the checkout."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packleader import locks
from packleader.agents.template import RunResult
from packleader.judge import run
from tests.test_judge_run import _run_cli, _write_repo, PASS_RAW


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


class Bl118Test(unittest.TestCase):
    def test_bl118_t1_acquire_in_a_given_folder(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl118-t1-") as tmp:
            d = Path(tmp) / "locks"
            first = locks.acquire("x", directory=d)
            self.assertTrue((d / "x.lock").exists())
            with self.assertRaises(locks.LockBusy):
                locks.acquire("x", directory=d)
            first.release()
            self.assertFalse((d / "x.lock").exists())
            third = locks.acquire("x", directory=d)
            third.release()

    def test_bl118_t2_wait_lock_waits_then_takes_it(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl118-t2-") as tmp:
            d = Path(tmp) / "locks"
            held = locks.acquire("x", directory=d)
            try:
                calls = []

                def _sleep(value):
                    calls.append(value)
                    if len(calls) == 2:
                        held.release()

                with mock.patch(
                    "packleader.judge.run.time.sleep", side_effect=_sleep
                ) as mock_sleep:
                    got = run._wait_lock(d, "x")
                self.assertIsNotNone(got)
                got.release()
                self.assertEqual(mock_sleep.call_count, 2)
                self.assertEqual(calls, [run.WT_PAUSE_S, run.WT_PAUSE_S])
            finally:
                held.release()

    def test_bl118_t3_wait_lock_gives_up(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl118-t3-") as tmp:
            d = Path(tmp) / "locks"
            held = locks.acquire("x", directory=d)
            try:
                with mock.patch(
                    "packleader.judge.run.time.sleep"
                ) as mock_sleep:
                    got = run._wait_lock(d, "x")
                self.assertIsNone(got)
                self.assertEqual(mock_sleep.call_count, run.WT_TRIES - 1)
            finally:
                held.release()

    @needs_git
    def test_bl118_t4_busy_lock_refuses_judge(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl118-t4-") as tmp:
            paths = _write_repo(tmp)
            with mock.patch(
                "packleader.judge.run._wait_lock", return_value=None
            ):
                code, _, err = _run_cli(
                    [
                        "judge", "run", paths["doc"],
                        "--source", paths["source"], "--root", tmp,
                    ]
                )
            self.assertEqual(code, 2)
            self.assertIn("another judge is preparing the checkout", err)

    @needs_git
    def test_bl118_t5_lock_held_while_worktree_added(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl118-t5-") as tmp:
            paths = _write_repo(tmp)
            real_git = run._git
            seen = []

            def _wrapped(repo, *args):
                if (
                    len(args) >= 2
                    and args[0] == "worktree"
                    and args[1] == "add"
                ):
                    lock_dir = (
                        Path(tmp) / ".packleader" / "judge" / "locks"
                    )
                    if lock_dir.exists():
                        seen.append(
                            sorted(
                                p.name for p in lock_dir.glob("*.lock")
                            )
                        )
                    else:
                        seen.append([])
                return real_git(repo, *args)

            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.judge.run._git", side_effect=_wrapped
            ), mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, _ = _run_cli(
                    [
                        "judge", "run", paths["doc"],
                        "--source", paths["source"], "--root", tmp,
                    ]
                )
            self.assertEqual(code, 0)
            self.assertEqual(len(seen), 1)
            self.assertEqual(len(seen[0]), 1)
            self.assertTrue(seen[0][0].startswith("wt-"))
            lock_dir = Path(tmp) / ".packleader" / "judge" / "locks"
            if lock_dir.exists():
                self.assertEqual(list(lock_dir.glob("*.lock")), [])
