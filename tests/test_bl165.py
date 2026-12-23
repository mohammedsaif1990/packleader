"""BL-165: judge checkouts live outside the project, only the last few kept."""

import os
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents.template import RunResult
from packleader.judge import run
from tests.support import temp_dir
from tests.test_judge_run import (
    PASS_RAW,
    _git,
    _run_cli,
    _write_repo,
    needs_git,
)


def _passing_run(paths, tmp):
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
        return _run_cli(argv)


def _porcelain_lines(tmp):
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
class OutsideProjectTest(unittest.TestCase):
    def test_t1_checkout_outside_project(self):
        with temp_dir(prefix="pl-test-bl165-t1-") as tmp:
            paths = _write_repo(tmp)
            code, _, _ = _passing_run(paths, tmp)
            self.assertEqual(code, 0)
            co = run.checkouts(tmp)
            names = [p.name for p in (co / "wt").iterdir()]
            self.assertEqual(len(names), 1)
            self.assertTrue((co / "used" / names[0]).exists())
            self.assertFalse(
                (Path(tmp) / ".packleader" / "judge" / "wt").exists()
            )
            here = os.path.normcase(
                os.path.abspath(str(Path(tmp) / ".packleader"))
            )
            for line in _porcelain_lines(tmp):
                if line.startswith("worktree "):
                    self.assertFalse(
                        os.path.normcase(line[len("worktree "):]).startswith(
                            here
                        )
                    )
            with temp_dir(prefix="pl-test-bl165-other-") as other:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_JUDGE_DIR": other}
                ):
                    self.assertEqual(
                        os.path.abspath(other),
                        str(run.checkouts(tmp).parent),
                    )
            with mock.patch.dict(os.environ, {"PACKLEADER_JUDGE_DIR": ""}):
                with mock.patch.object(
                    run.Path, "home", return_value=Path(tmp)
                ):
                    self.assertEqual(
                        Path(tmp) / ".packleader" / "judge",
                        run.checkouts(tmp).parent,
                    )
            self.assertNotEqual(
                run.checkouts(os.path.join(tmp, "a")),
                run.checkouts(os.path.join(tmp, "b")),
            )


@needs_git
class PruneRankTest(unittest.TestCase):
    def test_t2_rank_and_idle_rules(self):
        with temp_dir(prefix="pl-test-bl165-t2-") as tmp:
            _write_repo(tmp)
            co = Path(tmp) / "co"
            (co / "wt").mkdir(parents=True)
            now = time.time()
            aged = [
                ("app-a", 3),
                ("app-b", 4),
                ("app-c", 5),
                ("app-d", 6),
                ("web-a", 6),
            ]
            for name, _hours in aged:
                _git(
                    "worktree", "add", "--detach",
                    str(co / "wt" / name), "HEAD", cwd=tmp,
                )
            _git(
                "worktree", "add", "--detach",
                str(co / "wt" / "app-cur"), "HEAD", cwd=tmp,
            )
            for name, hours in aged:
                old = now - hours * 3600
                os.utime(str(co / "wt" / name), (old, old))
            got = run._prune_worktrees(co, co / "wt" / "app-cur")
            self.assertEqual(got, 2)
            for name in ("app-a", "app-b", "web-a", "app-cur"):
                self.assertTrue((co / "wt" / name).exists())
            for name in ("app-c", "app-d"):
                self.assertFalse((co / "wt" / name).exists())
            co2 = Path(tmp) / "co2"
            (co2 / "wt").mkdir(parents=True)
            for i in range(1, 6):
                name = "app-%d" % i
                _git(
                    "worktree", "add", "--detach",
                    str(co2 / "wt" / name), "HEAD", cwd=tmp,
                )
                young = time.time() - i * 60
                os.utime(str(co2 / "wt" / name), (young, young))
            self.assertEqual(
                run._prune_worktrees(co2, co2 / "wt" / "app-1"), 0
            )


@needs_git
class OldPlacePrunedTest(unittest.TestCase):
    def test_t3_old_place_removed(self):
        with temp_dir(prefix="pl-test-bl165-t3-") as tmp:
            paths = _write_repo(tmp)
            old_wt = Path(tmp) / ".packleader" / "judge" / "wt"
            old_wt.mkdir(parents=True)
            _git(
                "worktree", "add", "--detach",
                str(old_wt / "app-old"), "HEAD", cwd=tmp,
            )
            old = time.time() - 3 * 3600
            os.utime(str(old_wt / "app-old"), (old, old))
            iso = Path(tmp) / "iso"
            iso.mkdir()
            with mock.patch.dict(
                os.environ, {"PACKLEADER_JUDGE_DIR": str(iso)}
            ):
                code, out, _ = _passing_run(paths, tmp)
            self.assertEqual(code, 0)
            self.assertIn("removed 1 old judge checkout(s)", out)
            self.assertFalse(old_wt.exists())


@needs_git
class OtherProjectsPrunedTest(unittest.TestCase):
    def test_t4_other_folders_pruned(self):
        with temp_dir(prefix="pl-test-bl165-t4-") as tmp:
            paths = _write_repo(tmp)
            base = Path(tmp) / "J"
            (base / "gone" / "wt").mkdir(parents=True)
            (base / "other" / "wt").mkdir(parents=True)
            _git(
                "worktree", "add", "--detach",
                str(base / "gone" / "wt" / "app-old"), "HEAD", cwd=tmp,
            )
            old = time.time() - 2 * 86400
            os.utime(
                str(base / "gone" / "wt" / "app-old"), (old, old)
            )
            now = time.time()
            for i in range(1, 6):
                name = "web-%d" % i
                _git(
                    "worktree", "add", "--detach",
                    str(base / "other" / "wt" / name), "HEAD", cwd=tmp,
                )
                stamp = now - (i + 2) * 3600
                os.utime(
                    str(base / "other" / "wt" / name), (stamp, stamp)
                )
            with mock.patch.dict(
                os.environ, {"PACKLEADER_JUDGE_DIR": str(base)}
            ):
                code, _, _ = _passing_run(paths, tmp)
            self.assertEqual(code, 0)
            self.assertFalse(
                (base / "gone" / "wt" / "app-old").exists()
            )
            for name in ("web-1", "web-2", "web-3"):
                self.assertTrue(
                    (base / "other" / "wt" / name).exists()
                )
            for name in ("web-4", "web-5"):
                self.assertFalse(
                    (base / "other" / "wt" / name).exists()
                )


if __name__ == "__main__":
    unittest.main()
