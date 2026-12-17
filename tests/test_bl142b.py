"""BL-142b: per-product commit trailer that pl commit adds."""

import unittest

from packleader import commit as commit_mod
from packleader import config
from tests.support import temp_dir
from tests.test_commit import _commit, _set_verify_ok
from tests.test_verify import _git, _open_round, _write_config


class CommitTrailerAppendsTest(unittest.TestCase):
    def test_t1_appends_trailer(self):
        with temp_dir(prefix="pl-test-bl142b-t1-") as tmp:
            ctx = _open_round(tmp)
            _write_config(
                ctx["root"],
                verify_extra='[commit]\ntrailer = "Co-Authored-By: Bot <bot@example.com>"\n',
            )
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "do the thing")
            self.assertEqual(code, 0, out + err)
            raw = _git(repo, "cat-file", "commit", "HEAD")
            self.assertEqual(
                raw.split("\n\n", 1)[1],
                "do the thing\n\nCo-Authored-By: Bot <bot@example.com>\n",
            )


class CommitTrailerNoDuplicateTest(unittest.TestCase):
    def test_t2_already_has_trailer(self):
        with temp_dir(prefix="pl-test-bl142b-t2-") as tmp:
            ctx = _open_round(tmp)
            _write_config(
                ctx["root"],
                verify_extra='[commit]\ntrailer = "Co-Authored-By: Bot <bot@example.com>"\n',
            )
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(
                ctx, "-m", "do the thing\n\nCo-Authored-By: Bot <bot@example.com>"
            )
            self.assertEqual(code, 0, out + err)
            raw = _git(repo, "cat-file", "commit", "HEAD")
            stored = raw.split("\n\n", 1)[1]
            self.assertEqual(stored.count("Co-Authored-By:"), 1)


class WithTrailerSeparatorTest(unittest.TestCase):
    def test_t3_trailer_block_and_subject_only(self):
        self.assertEqual(
            commit_mod.with_trailer(
                "subject\n\nbody\n\nSigned-off-by: A <a@example.com>\n",
                "Co-Authored-By: B <b@example.com>",
            ),
            "subject\n\nbody\n\nSigned-off-by: A <a@example.com>\nCo-Authored-By: B <b@example.com>\n",
        )
        self.assertEqual(
            commit_mod.with_trailer("fix: x", "Co-Authored-By: B <b@example.com>"),
            "fix: x\n\nCo-Authored-By: B <b@example.com>\n",
        )


class WithTrailerPartialTest(unittest.TestCase):
    def test_t4_partial_and_none(self):
        self.assertEqual(
            commit_mod.with_trailer("m\n\nX-One: a\n", "X-One: a\nX-Two: b"),
            "m\n\nX-One: a\nX-Two: b\n",
        )
        self.assertEqual(commit_mod.with_trailer("m", None), "m")


class CommitConfigValidateTest(unittest.TestCase):
    def test_t5_commit_table_errors(self):
        with temp_dir(prefix="pl-test-bl142b-t5-") as tmp:
            ctx = _open_round(tmp)
            loaded = config.load(ctx["root"])
            self.assertEqual(loaded.errors, [])
            base = loaded.data
            data = dict(base)
            data["commit"] = {"trailer": "  "}
            errors, _warnings = config.validate(data)
            self.assertIn("commit.trailer: expected non-empty string", errors)
            data = dict(base)
            data["commit"] = "x"
            errors, _warnings = config.validate(data)
            self.assertIn("commit: expected table, got str", errors)
            data = dict(base)
            data["commit"] = {"trailer": "A: b", "other": 1}
            errors, warnings = config.validate(data)
            self.assertIn("unknown key 'commit.other' ignored", warnings)
            self.assertNotIn("unknown key 'commit' ignored", warnings)


class CommitTrailerConfigTest(unittest.TestCase):
    def test_t6_commit_trailer(self):
        self.assertEqual(
            config.commit_trailer({"commit": {"trailer": " A: b \n"}}), "A: b"
        )
        self.assertIsNone(config.commit_trailer({}))
        self.assertIsNone(config.commit_trailer({"commit": {"trailer": 3}}))


if __name__ == "__main__":
    unittest.main()
