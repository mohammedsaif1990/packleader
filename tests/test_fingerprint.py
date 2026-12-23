"""`tree_fingerprint` follows the worktree tree (BL-59, T1-T3)."""

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packleader import fingerprint
from tests.support import temp_dir
from tests.test_verify import _git


_HEX40 = re.compile(r"\A[0-9a-f]{40}\Z")


def _make_repo(tmp):
    """Init a repo with one committed file; return the repo path."""
    repo = Path(tmp) / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "config", "user.email", "fp@example.com")
    _git(repo, "config", "user.name", "Fp")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-m", "base")
    return repo


def _pl_fp_names():
    return {
        path.name
        for path in Path(tempfile.gettempdir()).iterdir()
        if path.name.startswith("pl-fp-")
    }


class FingerprintTreeTest(unittest.TestCase):
    def test_bl59_t1_fingerprint_follows_the_tree(self):
        with temp_dir(prefix="pl-test-fp-t1-") as tmp:
            repo = _make_repo(tmp)
            fp1 = fingerprint.tree_fingerprint(repo)
            self.assertIsInstance(fp1, str)
            self.assertRegex(fp1, _HEX40)
            self.assertEqual(fingerprint.tree_fingerprint(repo), fp1)
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fp2 = fingerprint.tree_fingerprint(repo)
            self.assertIsInstance(fp2, str)
            self.assertRegex(fp2, _HEX40)
            self.assertNotEqual(fp2, fp1)
            (repo / "b.py").write_text(
                "y = 1\n", encoding="utf-8", newline="\n"
            )
            fp3 = fingerprint.tree_fingerprint(repo)
            self.assertNotEqual(fp3, fp2)
            cached = _git(repo, "diff", "--cached", "--name-only").strip()
            self.assertEqual(cached, "")
            (repo / "a.py").write_text(
                "x = 1\n", encoding="utf-8", newline="\n"
            )
            (repo / "b.py").unlink()
            self.assertEqual(fingerprint.tree_fingerprint(repo), fp1)

    def test_bl59_t2_not_a_repo_gives_none(self):
        with temp_dir(prefix="pl-test-fp-t2a-") as tmp:
            self.assertIsNone(fingerprint.tree_fingerprint(tmp))
        with temp_dir(prefix="pl-test-fp-t2b-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "core.autocrlf", "false")
            _git(repo, "config", "user.email", "fp@example.com")
            _git(repo, "config", "user.name", "Fp")
            self.assertIsNone(fingerprint.tree_fingerprint(repo))

    def test_bl59_t3_temp_index_is_removed(self):
        # Its own temp folder: a second test run on the machine makes the same names in the shared one.
        with temp_dir(prefix="pl-test-fp-t3-") as tmp, temp_dir(prefix="pl-test-fp-t3-own-") as own:
            repo = _make_repo(tmp)
            with mock.patch.object(tempfile, "tempdir", own):
                self.assertIsNotNone(fingerprint.tree_fingerprint(repo))
                self.assertIsNone(fingerprint.tree_fingerprint(tmp))
                self.assertEqual(_pl_fp_names(), set())


if __name__ == "__main__":
    unittest.main()
