"""BL-142c `pl commit --push` and `pl round --push` (T1-T7)."""

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from packleader import commit as commit_mod
from tests.support import temp_dir
from tests.test_commit import _set_verify_ok
from tests.test_remote_commit import (
    FP,
    REMOTE_MSG_PATH,
    _remote_round,
    _RunGitFake,
    _UploadFake,
)
from tests.test_verify import _git, _open_round, _run


def _cap_call(func, *args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = func(*args, **kwargs)
    return result, out.getvalue(), err.getvalue()


def _add_bare_origin(tmp, repo):
    bare = Path(tmp) / "origin.git"
    bare.mkdir()
    _git(bare, "init", "--bare")
    _git(repo, "remote", "add", "origin", str(bare))
    return bare


def _changed_round(tmp, with_report=False):
    if with_report:
        ctx = _open_round(tmp, brief_text="brief\n", report_text="done\n")
    else:
        ctx = _open_round(tmp)
    _set_verify_ok(ctx)
    (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
    return ctx


class T1CommitPushOkTest(unittest.TestCase):
    def test_bl142c_t1_commit_push_ok(self):
        with temp_dir(prefix="pl-test-bl142c-t1-") as tmp:
            ctx = _changed_round(tmp)
            repo = ctx["repo"]
            bare = _add_bare_origin(tmp, repo)
            branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
            code, out, err = _run(
                ["commit", ctx["batch"], "-m", "x", "--push",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("push: ok wt", out)
            new_head = _git(repo, "rev-parse", "HEAD").strip()
            self.assertEqual(
                _git(bare, "rev-parse", branch).strip(), new_head
            )


class T2CommitPushNoOriginTest(unittest.TestCase):
    def test_bl142c_t2_commit_push_no_origin(self):
        with temp_dir(prefix="pl-test-bl142c-t2-") as tmp:
            ctx = _changed_round(tmp)
            repo = ctx["repo"]
            old_head = _git(repo, "rev-parse", "HEAD").strip()
            code, out, err = _run(
                ["commit", ctx["batch"], "-m", "x", "--push",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 3, out + err)
            self.assertIn("commit: ok", out)
            self.assertIn("push: fail", out)
            self.assertIn("git push -u origin HEAD", out)
            new_head = _git(repo, "rev-parse", "HEAD").strip()
            self.assertNotEqual(new_head, old_head)


class T3CommitNoPushTest(unittest.TestCase):
    def test_bl142c_t3_commit_no_push(self):
        with temp_dir(prefix="pl-test-bl142c-t3-") as tmp:
            ctx = _changed_round(tmp)
            bare = _add_bare_origin(tmp, ctx["repo"])
            code, out, err = _run(
                ["commit", ctx["batch"], "-m", "x",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("push:", out)
            self.assertEqual(
                _git(bare, "for-each-ref").strip(), ""
            )


class T4RoundPushOkTest(unittest.TestCase):
    def test_bl142c_t4_round_push_ok(self):
        with temp_dir(prefix="pl-test-bl142c-t4-") as tmp:
            ctx = _open_round(tmp, brief_text="brief\n", report_text="done\n")
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            bare = _add_bare_origin(tmp, ctx["repo"])
            branch = _git(
                ctx["repo"], "rev-parse", "--abbrev-ref", "HEAD"
            ).strip()
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "x", "--push",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("push: ok", out)
            new_head = _git(ctx["repo"], "rev-parse", "HEAD").strip()
            self.assertEqual(
                out.splitlines()[-1], "round: ok %s" % new_head[:12]
            )
            self.assertEqual(
                _git(bare, "rev-parse", branch).strip(), new_head
            )


class T5RoundPushNoCommitTest(unittest.TestCase):
    def test_bl142c_t5_round_push_no_commit(self):
        with temp_dir(prefix="pl-test-bl142c-t5-") as tmp:
            ctx = _open_round(tmp, brief_text="brief\n", report_text="done\n")
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "x", "--push",
                 "--no-commit", "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn(
                "--push and --no-commit cannot be used together", err
            )


class T6RoundPushFailTest(unittest.TestCase):
    def test_bl142c_t6_round_push_fail(self):
        with temp_dir(prefix="pl-test-bl142c-t6-") as tmp:
            ctx = _open_round(tmp, brief_text="brief\n", report_text="done\n")
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "x", "--push",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 3, out + err)
            self.assertIn(
                "round: committed, but the push failed (rc 3)", out
            )
            self.assertNotIn("stopped at commit", out)


class _PushFailFake(_RunGitFake):
    def __call__(self, host, repo, *args):
        if args[:1] == ("push",):
            return (None, "rejected")
        return super().__call__(host, repo, *args)


class T7RemotePushTest(unittest.TestCase):
    def test_bl142c_t7_remote_push(self):
        with temp_dir(prefix="pl-test-bl142c-t7-") as tmp:
            root, batch, n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake()
            up_fake = _UploadFake()
            with mock.patch.object(
                commit_mod.remote_git, "run_git", side_effect=run_fake
            ), mock.patch.object(
                commit_mod.remote_git, "tree_fingerprint", return_value=FP
            ), mock.patch.object(
                commit_mod.remote_git, "upload", side_effect=up_fake
            ), mock.patch.object(commit_mod.jobs, "state"):
                code, out, err = _cap_call(
                    commit_mod.run, root, batch, "m",
                    member="app", push=True,
                )
            self.assertEqual(code, 0, out + err)
            args = run_fake.git_args()
            self.assertIn(("push", "-u", "origin", "HEAD"), args)
            self.assertGreater(
                args.index(("push", "-u", "origin", "HEAD")),
                args.index(("commit", "-q", "-F", REMOTE_MSG_PATH)),
            )

    def test_bl142c_t7_remote_push_fail(self):
        with temp_dir(prefix="pl-test-bl142c-t7b-") as tmp:
            root, batch, n = _remote_round(tmp, verify_tree=FP)
            run_fake = _PushFailFake()
            up_fake = _UploadFake()
            with mock.patch.object(
                commit_mod.remote_git, "run_git", side_effect=run_fake
            ), mock.patch.object(
                commit_mod.remote_git, "tree_fingerprint", return_value=FP
            ), mock.patch.object(
                commit_mod.remote_git, "upload", side_effect=up_fake
            ), mock.patch.object(commit_mod.jobs, "state"):
                code, out, err = _cap_call(
                    commit_mod.run, root, batch, "m",
                    member="app", push=True,
                )
            self.assertEqual(code, 3, out + err)
            self.assertIn("push: fail rejected", out)


if __name__ == "__main__":
    unittest.main()
