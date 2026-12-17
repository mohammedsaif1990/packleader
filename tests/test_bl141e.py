"""BL-141e: the cite check rejects a cite to a file git does not track."""

import os
import shutil
import subprocess
import unittest

from packleader.judge import cites, gate
from tests.support import temp_dir
from tests.test_judge_gate import _run_cli, _write_repo


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _repo(tmp):
    subprocess.run(
        ["git", "init"],
        cwd=tmp,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _write_repo(tmp)
    subprocess.run(
        ["git", "add", "."],
        cwd=tmp,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _write_text(os.path.join(tmp, "new.txt"), "a\nb\n")


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class CitesUntrackedTest(unittest.TestCase):
    def test_t1_untracked_file_is_a_problem(self):
        # T1 (Do 1, Do 2): Red on base: no problem.
        with temp_dir(prefix="pl-test-141e-") as tmp:
            _repo(tmp)
            problems, report = cites.scan("new.txt:1\n", [tmp])
            self.assertEqual(len(problems), 1)
            self.assertIn("new.txt is not tracked by git", problems[0])
            self.assertEqual(report, "")

    def test_t2_disk_root_reads_on_disk(self):
        # T2 (Do 1): Red on base: TypeError (unexpected argument).
        with temp_dir(prefix="pl-test-141e-") as tmp:
            _repo(tmp)
            problems, report = cites.scan("new.txt:1\n", [tmp], disk_roots=[tmp])
            self.assertEqual(problems, [])
            self.assertIn("--- new.txt:1", report)

    def test_t3_tracked_file_passes(self):
        # T3 (Do 1): regression guard (passes on base: the file exists).
        with temp_dir(prefix="pl-test-141e-") as tmp:
            _repo(tmp)
            problems, _ = cites.scan("pkg/a.txt:2\n", [tmp])
            self.assertEqual(problems, [])

    def test_t4_non_repo_folder_is_not_checked(self):
        # T4 (Do 1): regression guard (passes on base: the file exists).
        with temp_dir(prefix="pl-test-141e-") as folder:
            _write_text(os.path.join(folder, "plain.txt"), "a\nb\n")
            problems, _ = cites.scan("plain.txt:1\n", [folder])
            self.assertEqual(problems, [])


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class GateUntrackedTest(unittest.TestCase):
    def test_t5_gate_reports_untracked_unless_disk_root(self):
        # T5 (Do 3): Red on base: the first part has no such problem.
        with temp_dir(prefix="pl-test-141e-") as tmp:
            _repo(tmp)
            problems = gate.check(gate.document("new.txt:1\n"), [tmp])
            self.assertTrue(
                any(
                    p.startswith("cite: new.txt is not tracked by git")
                    for p in problems
                )
            )
            problems_disk = gate.check(
                gate.document("new.txt:1\n"), [tmp], disk_roots=[tmp]
            )
            self.assertFalse(any("not tracked" in p for p in problems_disk))


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class CliUntrackedTest(unittest.TestCase):
    def test_t6_cites_cli_rejects_untracked_unless_cite_root(self):
        # T6 (Do 4): Red on base: the first call has code 0.
        with temp_dir(prefix="pl-test-141e-") as tmp:
            _repo(tmp)
            refs = os.path.join(tmp, "refs.md")
            _write_text(refs, "new.txt:1\n")
            code, out, err = _run_cli(["judge", "cites", refs, "--root", tmp])
            self.assertEqual(code, 1)
            self.assertIn("not tracked by git", out)
            with temp_dir(prefix="pl-test-141e-other-") as other:
                code, out, err = _run_cli(
                    ["judge", "cites", refs, "--root", other, "--cite-root", tmp]
                )
            self.assertEqual(code, 0)

    def test_t7_gate_cli_rejects_untracked_unless_cite_root(self):
        # T7 (Do 4): Red on base: the first call prints no such line.
        with temp_dir(prefix="pl-test-141e-") as tmp:
            _repo(tmp)
            refs = os.path.join(tmp, "refs.md")
            _write_text(refs, "new.txt:1\n")
            code, out, err = _run_cli(["judge", "gate", refs, "--root", tmp])
            self.assertIn("not tracked by git", out)
            code, out, err = _run_cli(
                ["judge", "gate", refs, "--root", tmp, "--cite-root", tmp]
            )
            self.assertNotIn("not tracked by git", out)


if __name__ == "__main__":
    unittest.main()
