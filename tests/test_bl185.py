"""BL-185: `pl verify` and `pl commit` name `pl rebase` when moved to a newer base."""

import unittest

from tests.support import temp_dir
from tests.test_commit import _set_verify_ok
from tests.test_verify import _add_test_file, _git, _open_round, _run, _verify


def _round(tmp):
    ctx = _open_round(
        tmp,
        brief_text="# brief\n\n- T1 do the thing\n",
        report_text="Implemented; test_alpha passes.\n",
    )
    _git(ctx["repo"], "branch", "-M", "main")
    _git(ctx["repo"], "checkout", "-q", "-b", "wt")
    return ctx


def _move_main(ctx):
    repo = ctx["repo"]
    _git(repo, "checkout", "-q", "main")
    (repo / "other.py").write_text("y = 1\n", encoding="utf-8", newline="\n")
    _git(repo, "add", "other.py")
    _git(repo, "commit", "-q", "-m", "other batch")
    _git(repo, "checkout", "-q", "wt")


def _change(ctx):
    repo = ctx["repo"]
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
    _add_test_file(repo)


def _commit(ctx):
    return _run(["commit", ctx["batch"], "-m", "m", "--root", ctx["root"]])


class MovedBaseTest(unittest.TestCase):
    def test_bl185_t1_verify_stops_and_names_rebase(self):
        with temp_dir(prefix="pl-test-bl185-t1-") as tmp:
            ctx = _round(tmp)
            _move_main(ctx)
            _git(ctx["repo"], "merge", "-q", "--ff-only", "main")
            _change(ctx)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 2)
            self.assertIn("was moved to a newer base", err)
            self.assertIn(
                'run pl rebase "%s" --member app --round 1' % ctx["batch"],
                err,
            )
            self.assertNotIn("other.py", out)
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)

    def test_bl185_t2_merge_of_a_newer_base_counts(self):
        with temp_dir(prefix="pl-test-bl185-t2-") as tmp:
            ctx = _round(tmp)
            _move_main(ctx)
            _git(
                ctx["repo"], "merge", "-q", "--no-ff",
                "-m", "take main", "main",
            )
            _change(ctx)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 2)
            self.assertIn("was moved to a newer base", err)

    def test_bl185_t3_commit_refusal_names_rebase(self):
        with temp_dir(prefix="pl-test-bl185-t3-") as tmp:
            ctx = _round(tmp)
            _set_verify_ok(ctx)
            _move_main(ctx)
            _git(ctx["repo"], "merge", "-q", "--ff-only", "main")
            code, out, err = _commit(ctx)
            self.assertNotEqual(code, 0)
            self.assertIn("REFUSED HEAD moved after put", out)
            self.assertIn(
                'run pl rebase "%s" --member app --round 1' % ctx["batch"],
                out,
            )

    def test_bl185_t4_commit_made_in_the_worktree(self):
        with temp_dir(prefix="pl-test-bl185-t4-") as tmp:
            ctx = _round(tmp)
            _change(ctx)
            _git(ctx["repo"], "add", "a.py", "tests/test_a.py")
            _git(ctx["repo"], "commit", "-q", "-m", "agent did it")
            own = _git(ctx["repo"], "rev-parse", "--short", "HEAD").strip()
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            code, out, err = _commit(ctx)
            self.assertNotEqual(code, 0)
            self.assertIn(
                "made in the worktree, not by pl commit: %s agent did it"
                % own,
                out,
            )
            self.assertIn("run git reset --soft %s~1 there" % own, out)
            self.assertNotIn("pl rebase", out)

    def test_bl185_t5_own_commit_on_a_newer_base(self):
        with temp_dir(prefix="pl-test-bl185-t5-") as tmp:
            ctx = _round(tmp)
            _set_verify_ok(ctx)
            _move_main(ctx)
            _git(ctx["repo"], "merge", "-q", "--ff-only", "main")
            _change(ctx)
            _git(ctx["repo"], "commit", "-qam", "agent did it")
            own = _git(ctx["repo"], "rev-parse", "--short", "HEAD").strip()
            code, out, err = _commit(ctx)
            self.assertNotEqual(code, 0)
            self.assertIn("git reset --soft %s~1" % own, out)
            self.assertNotIn("other batch", out)
            _git(ctx["repo"], "reset", "-q", "--soft", "%s~1" % own)
            code, out, err = _commit(ctx)
            self.assertNotEqual(code, 0)
            self.assertIn("run pl rebase", out)

    def test_bl185_t6_own_commit_and_a_merge(self):
        with temp_dir(prefix="pl-test-bl185-t6-") as tmp:
            ctx = _round(tmp)
            _set_verify_ok(ctx)
            _move_main(ctx)
            _change(ctx)
            _git(ctx["repo"], "commit", "-qam", "agent did it")
            _git(
                ctx["repo"], "merge", "-q", "--no-ff",
                "-m", "take main", "main",
            )
            code, out, err = _commit(ctx)
            self.assertNotEqual(code, 0)
            self.assertIn("agent did it", out)
            self.assertNotIn("git reset", out)

    def test_bl185_t7_head_without_the_base(self):
        with temp_dir(prefix="pl-test-bl185-t7-") as tmp:
            ctx = _round(tmp)
            _git(ctx["repo"], "checkout", "-q", "--orphan", "other")
            _git(ctx["repo"], "commit", "-q", "-m", "other")
            _change(ctx)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 2, out + err)
            self.assertIn("was moved to a history without its base; run pl rebase", err)
            code, out, err = _commit(ctx)
            self.assertNotEqual(code, 0)
            self.assertRegex(
                out,
                r"(?m)^REFUSED HEAD moved after put \(HEAD \w+, base \w+\); the worktree was moved to a history without its base: run pl rebase ",
            )


if __name__ == "__main__":
    unittest.main()
