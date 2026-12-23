"""BL-140a: prune stale judge checkouts, fetch missing ref (audit/158)."""

import os
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import locks
from packleader.agents.template import RunResult
from packleader.judge import run
from tests.support import temp_dir
from tests.test_judge_run import (
    PASS_RAW,
    _git,
    _run_cli,
    _write_repo,
    _wt_names,
    needs_git,
)


def _add_checkout(tmp, judge_dir, name):
    _git(
        "worktree", "add", "--detach",
        str(judge_dir / "wt" / name), "HEAD", cwd=tmp,
    )


def _porcelain(tmp):
    proc = subprocess.run(
        ["git", "-C", tmp, "worktree", "list", "--porcelain"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        universal_newlines=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.stdout.splitlines()


@needs_git
class PruneOldCheckoutTest(unittest.TestCase):
    def test_t1_old_checkout_removed(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            _write_repo(tmp)
            judge_dir = Path(tmp) / ".packleader" / "judge"
            old = time.time() - 2 * 86400
            _add_checkout(tmp, judge_dir, "app-old")
            _add_checkout(tmp, judge_dir, "app-new")
            _add_checkout(tmp, judge_dir, "app-cur")
            os.utime(str(judge_dir / "wt" / "app-old"), (old, old))
            got = run._prune_worktrees(
                judge_dir, judge_dir / "wt" / "app-cur")
            self.assertEqual(got, 1)
            self.assertFalse((judge_dir / "wt" / "app-old").exists())
            lines = _porcelain(tmp)
            for line in lines:
                if line.startswith("worktree "):
                    self.assertNotIn("app-old", line)
            self.assertTrue((judge_dir / "wt" / "app-new").exists())
            self.assertTrue((judge_dir / "wt" / "app-cur").exists())


@needs_git
class PruneStampedCheckoutTest(unittest.TestCase):
    def test_t2_old_stamp_removed(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            _write_repo(tmp)
            judge_dir = Path(tmp) / ".packleader" / "judge"
            old = time.time() - 2 * 86400
            _add_checkout(tmp, judge_dir, "app-stamp")
            used = judge_dir / "used"
            used.mkdir(parents=True, exist_ok=True)
            stamp = used / "app-stamp"
            stamp.write_text("2026-12-10T00:00:01Z\n", encoding="utf-8")
            os.utime(str(stamp), (old, old))
            got = run._prune_worktrees(
                judge_dir, judge_dir / "wt" / "app-keep")
            self.assertEqual(got, 1)
            self.assertFalse((judge_dir / "wt" / "app-stamp").exists())
            self.assertFalse(stamp.exists())


@needs_git
class PruneStrayFolderTest(unittest.TestCase):
    def test_t3_stray_folder_kept(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            _write_repo(tmp)
            judge_dir = Path(tmp) / ".packleader" / "judge"
            old = time.time() - 2 * 86400
            stray = judge_dir / "wt" / "stray"
            stray.mkdir(parents=True, exist_ok=True)
            (stray / "x.txt").write_text("x\n", encoding="utf-8")
            os.utime(str(stray), (old, old))
            got = run._prune_worktrees(
                judge_dir, judge_dir / "wt" / "app-keep")
            self.assertEqual(got, 0)
            self.assertTrue(stray.is_dir())
            self.assertTrue((stray / "x.txt").exists())


@needs_git
class PruneBusyCheckoutTest(unittest.TestCase):
    def test_t4_locked_checkout_kept(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            _write_repo(tmp)
            judge_dir = Path(tmp) / ".packleader" / "judge"
            old = time.time() - 2 * 86400
            _add_checkout(tmp, judge_dir, "app-busy")
            os.utime(str(judge_dir / "wt" / "app-busy"), (old, old))
            target = judge_dir / "wt" / "app-busy"
            lock = locks.acquire(
                "wt-" + locks.worktree_key(target),
                directory=judge_dir / "locks",
            )
            try:
                got = run._prune_worktrees(
                    judge_dir, judge_dir / "wt" / "app-keep")
            finally:
                lock.release()
            self.assertEqual(got, 0)
            self.assertTrue(target.is_dir())


@needs_git
class PruneRaceStampTest(unittest.TestCase):
    def test_t9_race_stamp_kept(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            _write_repo(tmp)
            judge_dir = Path(tmp) / ".packleader" / "judge"
            old = time.time() - 2 * 86400
            _add_checkout(tmp, judge_dir, "app-race")
            os.utime(str(judge_dir / "wt" / "app-race"), (old, old))
            real = locks.acquire

            def _side(name, *args, **kwargs):
                used = judge_dir / "used"
                used.mkdir(parents=True, exist_ok=True)
                (used / "app-race").write_text(
                    "2030-01-01T00:00:01Z\n", encoding="utf-8")
                return real(name, *args, **kwargs)

            with mock.patch.object(run.locks, "acquire", side_effect=_side):
                got = run._prune_worktrees(
                    judge_dir, judge_dir / "wt" / "app-keep")
            self.assertEqual(got, 0)
            self.assertTrue((judge_dir / "wt" / "app-race").is_dir())


@needs_git
class JudgeRunStampTest(unittest.TestCase):
    def test_t5_run_leaves_stamp(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            paths = _write_repo(tmp)
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, _ = _run_cli(argv)
            self.assertEqual(code, 0)
            judge_dir = Path(tmp) / ".packleader" / "judge"
            names = _wt_names(tmp)
            self.assertEqual(len(names), 1)
            stamp = run.checkouts(tmp) / "used" / names[0]
            self.assertTrue(stamp.exists())
            text = stamp.read_text(encoding="utf-8")
            self.assertTrue(text.strip().endswith("Z"))


@needs_git
class JudgeRunFetchRefTest(unittest.TestCase):
    def test_t6_missing_ref_fetched(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            paths = _write_repo(tmp)
            with temp_dir(prefix="pl-test-bl140a-other-") as parent:
                other = str(Path(parent) / "other")
                subprocess.run(
                    ["git", "clone", "-q", tmp, other],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                _git(
                    "-c", "user.email=t@t",
                    "-c", "user.name=t",
                    "commit", "--allow-empty", "-q", "-m", "two",
                    cwd=other,
                )
                proc = subprocess.run(
                    ["git", "-C", other, "rev-parse", "HEAD"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    universal_newlines=True,
                    encoding="utf-8",
                    errors="replace",
                    check=True,
                )
                sha = proc.stdout.strip()
                _git("remote", "add", "origin", other, cwd=tmp)
                argv = [
                    "judge", "run", paths["doc"],
                    "--source", paths["source"], "--root", tmp,
                    "--ref", sha,
                ]
                ok_result = RunResult("j1", "DONE", 0, 1.0, False)
                with mock.patch(
                    "packleader.agents.template.run_and_wait",
                    return_value=ok_result,
                ), mock.patch(
                    "packleader.jobs.output", return_value=PASS_RAW
                ):
                    code, _, _ = _run_cli(argv)
                self.assertEqual(code, 0)
                names = _wt_names(tmp)
                self.assertEqual(len(names), 1)
                self.assertTrue(names[0].endswith(sha[:12]))


@needs_git
class JudgeRunMissingRefTest(unittest.TestCase):
    def test_t7_no_remote_says_even_after_fetch(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            paths = _write_repo(tmp)
            ref = "0123456789abcdef0123456789abcdef01234567"
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
                "--ref", ref,
            ]
            code, _, err = _run_cli(argv)
            self.assertEqual(code, 2)
            self.assertIn("ref %s is not in" % ref, err)
            self.assertIn("even after git fetch there", err)

    def test_t8_bad_remote_says_fetch_failed(self):
        with temp_dir(prefix="pl-test-bl140a-") as tmp:
            paths = _write_repo(tmp)
            _git(
                "remote", "add", "origin",
                str(Path(tmp) / "nope"), cwd=tmp,
            )
            ref = "0123456789abcdef0123456789abcdef01234567"
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
                "--ref", ref,
            ]
            code, _, err = _run_cli(argv)
            self.assertEqual(code, 2)
            self.assertIn("is not in", err)
            self.assertIn("git fetch there failed", err)


if __name__ == "__main__":
    unittest.main()
