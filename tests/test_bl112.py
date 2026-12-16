"""BL-112a: `.radarhound/` is never part of a round's change."""

import unittest

from packleader import fingerprint
from tests.support import temp_dir
from tests.test_commit import _commit, _names_only, _set_verify_ok
from tests.test_verify import _git, _open_round, _verify


class ToolFolderTest(unittest.TestCase):
    def test_t1_verify_ignores_radarhound(self):
        with temp_dir(prefix="pl-test-bl112a-t1-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            repo = ctx["repo"]
            (repo / "a.py").write_text(
                "x = 1\ny = 2\n", encoding="utf-8", newline="\n"
            )
            tool_dir = repo / ".radarhound"
            tool_dir.mkdir(parents=True, exist_ok=True)
            (tool_dir / "review.md").write_bytes(b"line one\r\nline two\r\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("verify app r1: 1 files, +1 -0", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)
            self.assertNotIn(".radarhound", out)

    def test_t2_commit_leaves_radarhound_untracked(self):
        with temp_dir(prefix="pl-test-bl112a-t2-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            tool_dir = repo / ".radarhound"
            tool_dir.mkdir(parents=True, exist_ok=True)
            (tool_dir / "review.md").write_text(
                "notes\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _commit(ctx, "-m", "keep the folder out")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertEqual(_names_only(repo), ["a.py"])
            status = _git(
                repo, "status", "--porcelain", "--untracked-files=all"
            )
            self.assertIn("?? .radarhound/review.md", status)

    def test_t3_commit_only_radarhound_is_nothing(self):
        with temp_dir(prefix="pl-test-bl112a-t3-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            tool_dir = repo / ".radarhound"
            tool_dir.mkdir(parents=True, exist_ok=True)
            (tool_dir / "review.md").write_text(
                "notes\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _commit(ctx, "-m", "nothing")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED nothing to commit", out)

    def test_t4_fingerprint_ignores_radarhound(self):
        with temp_dir(prefix="pl-test-bl112a-t4-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            before = fingerprint.tree_fingerprint(str(repo))
            tool_dir = repo / ".radarhound"
            tool_dir.mkdir(parents=True, exist_ok=True)
            (tool_dir / "review.md").write_text(
                "notes\n", encoding="utf-8", newline="\n"
            )
            after = fingerprint.tree_fingerprint(str(repo))
            self.assertIsNotNone(before)
            self.assertEqual(before, after)
            self.assertEqual(
                fingerprint.TOOL_PATHSPEC,
                ("--", ".", ":(exclude).radarhound"),
            )


if __name__ == "__main__":
    unittest.main()
