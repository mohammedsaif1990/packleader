"""BL-127b: `pl worktree add` initialises submodules in the new worktree."""

import unittest
from pathlib import Path
from unittest import mock

from packleader import worktree
from tests.support import temp_dir
from tests.test_worktree import _git, _repo, _run_cli, needs_git


@needs_git
class WorktreeSubmoduleTest(unittest.TestCase):
    def test_t1_submodule_init_called(self):
        with temp_dir(prefix="pl-test-bl127-") as tmp:
            repo = _repo(tmp)
            (Path(repo) / ".gitmodules").write_text("# none\n", encoding="utf-8")
            _git("add", ".", cwd=repo)
            _git(
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=t",
                "commit",
                "-q",
                "-m",
                "mods",
                cwd=repo,
            )
            real = worktree._git
            seen = []

            def spy(repo_dir, *args):
                seen.append(args)
                return real(repo_dir, *args)

            with mock.patch.object(worktree, "_git", new=spy):
                code, _out, _err = _run_cli(
                    ["worktree", "add", "feat-a", "--root", repo]
                )
            self.assertEqual(code, 0)
            self.assertIn(
                ("submodule", "update", "--init", "--recursive"), seen
            )

    def test_t2_no_gitmodules_no_submodule_call(self):
        with temp_dir(prefix="pl-test-bl127-") as tmp:
            repo = _repo(tmp)
            real = worktree._git
            seen = []

            def spy(repo_dir, *args):
                seen.append(args)
                return real(repo_dir, *args)

            with mock.patch.object(worktree, "_git", new=spy):
                code, _out, _err = _run_cli(
                    ["worktree", "add", "feat-a", "--root", repo]
                )
            self.assertEqual(code, 0)
            self.assertFalse(
                any(len(args) > 0 and args[0] == "submodule" for args in seen)
            )

    def test_t3_submodule_failure_warns_and_keeps_worktree(self):
        with temp_dir(prefix="pl-test-bl127-") as tmp:
            repo = _repo(tmp)
            (Path(repo) / ".gitmodules").write_text("# none\n", encoding="utf-8")
            _git("add", ".", cwd=repo)
            _git(
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=t",
                "commit",
                "-q",
                "-m",
                "mods",
                cwd=repo,
            )
            real = worktree._git

            def spy(repo_dir, *args):
                if len(args) > 0 and args[0] == "submodule":
                    return (None, "boom")
                return real(repo_dir, *args)

            with mock.patch.object(worktree, "_git", new=spy):
                code, _out, err = _run_cli(
                    ["worktree", "add", "feat-a", "--root", repo]
                )
            self.assertEqual(code, 0)
            self.assertIn("warning: submodule init failed: boom", err)
            wt = Path(repo).resolve().parent / "my repo-wt" / "feat-a"
            self.assertTrue(wt.is_dir())


if __name__ == "__main__":
    unittest.main()
