"""BL-159: `pl commit` and the tree check work when `.radarhound` is git-ignored."""

import re
import unittest
from pathlib import Path

from packleader import fingerprint
from tests.support import temp_dir
from tests.test_commit import _commit, _names_only, _set_verify_ok
from tests.test_verify import _git, _open_round


_HEX40 = re.compile(r"\A[0-9a-f]{40}\Z")


def _ignore(repo):
    """Ignore `.radarhound` via `.git/info/exclude`, without touching `.gitignore`."""
    info = Path(repo) / ".git" / "info"
    info.mkdir(parents=True, exist_ok=True)
    with open(info / "exclude", "a", encoding="utf-8", newline="\n") as handle:
        handle.write(".radarhound\n")


def _tool_file(repo):
    """Write an untracked tool file under `.radarhound/`."""
    tool_dir = Path(repo) / ".radarhound"
    tool_dir.mkdir(parents=True, exist_ok=True)
    (tool_dir / "review.md").write_text("notes\n", encoding="utf-8", newline="\n")


class IgnoredToolFolderTest(unittest.TestCase):
    def test_t1_commit_ok_when_radarhound_ignored(self):
        with temp_dir(prefix="pl-test-bl159-t1-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            _ignore(repo)
            _tool_file(repo)
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "ignored tool folder")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertEqual(_names_only(repo), ["a.py"])

    def test_t2_fingerprint_ignores_radarhound_when_ignored(self):
        with temp_dir(prefix="pl-test-bl159-t2-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            _ignore(repo)
            before = fingerprint.tree_fingerprint(str(repo))
            self.assertIsInstance(before, str)
            self.assertRegex(before, _HEX40)
            _tool_file(repo)
            after = fingerprint.tree_fingerprint(str(repo))
            self.assertIsInstance(after, str)
            self.assertRegex(after, _HEX40)
            self.assertEqual(before, after)
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            changed = fingerprint.tree_fingerprint(str(repo))
            self.assertIsInstance(changed, str)
            self.assertRegex(changed, _HEX40)
            self.assertNotEqual(changed, before)

    def test_t3_add_pathspec_follows_ignore_rules(self):
        with temp_dir(prefix="pl-test-bl159-t3-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            _ignore(repo)
            self.assertEqual(fingerprint.add_pathspec(str(repo)), ("--", "."))
            with temp_dir(prefix="pl-test-bl159-t3b-") as tmp2:
                ctx2 = _open_round(tmp2)
                repo2 = ctx2["repo"]
                self.assertEqual(
                    fingerprint.add_pathspec(str(repo2)),
                    fingerprint.TOOL_PATHSPEC,
                )
            with temp_dir(prefix="pl-test-bl159-t3c-") as tmp3:
                plain = Path(tmp3) / "plain"
                plain.mkdir()
                self.assertEqual(
                    fingerprint.add_pathspec(str(plain)),
                    fingerprint.TOOL_PATHSPEC,
                )

    def test_t4_only_ignored_folder_is_nothing_to_commit(self):
        with temp_dir(prefix="pl-test-bl159-t4-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            _ignore(repo)
            _tool_file(repo)
            code, out, err = _commit(ctx, "-m", "nothing")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED nothing to commit", out)


if __name__ == "__main__":
    unittest.main()
