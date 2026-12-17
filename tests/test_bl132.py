"""`pl worktree add` prints its batch folder (BL-132a)."""

import unittest
from pathlib import Path

from tests.support import temp_dir
from tests.test_worktree import _repo, _run_cli, needs_git


@needs_git
class WorktreeBatchTest(unittest.TestCase):
    def test_t1_batch_line_after_branch(self):
        with temp_dir(prefix="pl-test-bl132-") as tmp:
            repo = _repo(tmp)
            (Path(repo) / "audit" / "03-feat-a").mkdir(parents=True)
            code, out, _ = _run_cli(["worktree", "add", "feat-a", "--root", repo])
            self.assertEqual(code, 0)
            lines = out.splitlines()
            want = "batch %s" % (Path(repo) / "audit" / "03-feat-a")
            self.assertIn(want, lines)
            branch_at = next(
                i
                for i, line in enumerate(lines)
                if line.startswith("branch feat-a from main (")
            )
            batch_at = lines.index(want)
            self.assertGreater(batch_at, branch_at)

    def test_t2_no_audit_folder_no_batch(self):
        with temp_dir(prefix="pl-test-bl132-") as tmp:
            repo = _repo(tmp)
            code, out, _ = _run_cli(["worktree", "add", "feat-a", "--root", repo])
            self.assertEqual(code, 0)
            self.assertFalse(
                any(line.startswith("batch ") for line in out.splitlines())
            )

    def test_t3_non_matches_no_batch(self):
        with temp_dir(prefix="pl-test-bl132-") as tmp:
            repo = _repo(tmp)
            (Path(repo) / "audit" / "07-feat-a-2").mkdir(parents=True)
            (Path(repo) / "audit" / "02-other").mkdir(parents=True)
            (Path(repo) / "audit" / "05-feat-a").write_text("x", encoding="utf-8")
            code, out, _ = _run_cli(["worktree", "add", "feat-a", "--root", repo])
            self.assertEqual(code, 0)
            self.assertFalse(
                any(line.startswith("batch ") for line in out.splitlines())
            )

    def test_t4_two_folders_sorted_numerically(self):
        with temp_dir(prefix="pl-test-bl132-") as tmp:
            repo = _repo(tmp)
            (Path(repo) / "audit" / "10-feat-a").mkdir(parents=True)
            (Path(repo) / "audit" / "9-feat-a").mkdir(parents=True)
            code, out, _ = _run_cli(["worktree", "add", "feat-a", "--root", repo])
            self.assertEqual(code, 0)
            batch = [
                line for line in out.splitlines() if line.startswith("batch ")
            ]
            self.assertEqual(
                batch,
                [
                    "batch %s" % (Path(repo) / "audit" / "9-feat-a"),
                    "batch %s" % (Path(repo) / "audit" / "10-feat-a"),
                ],
            )

    def test_t5_refused_add_no_batch(self):
        with temp_dir(prefix="pl-test-bl132-") as tmp:
            repo = _repo(tmp)
            (Path(repo) / "audit" / "03-feat-a").mkdir(parents=True)
            code, _, _ = _run_cli(["worktree", "add", "feat-a", "--root", repo])
            self.assertEqual(code, 0)
            code, out, err = _run_cli(["worktree", "add", "feat-a", "--root", repo])
            self.assertEqual(code, 2)
            self.assertIn("feat-a", err + out)
            self.assertFalse(
                any(line.startswith("batch ") for line in out.splitlines())
            )


if __name__ == "__main__":
    unittest.main()
