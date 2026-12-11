"""`pl commit` one implemented, verified, gated round (B5b-4, audit/39)."""

import contextlib
import io
import os
import stat
import unittest
from unittest import mock

from packleader import cli
from packleader import commit as commit_mod
from packleader import fingerprint
from packleader import locks
from packleader.jobs import JobError, JobState
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_verify import _git, _open_round, _run, _write_config


def _set_verify_ok(ctx, outcome="ok", tree=None):
    """Record a verify step with `outcome` and save the state."""
    data = state.load(ctx["batch"])
    if tree is None:
        state.set_step(data, "app", ctx["n"], "verify", outcome=outcome)
    else:
        state.set_step(
            data, "app", ctx["n"], "verify", outcome=outcome, tree=tree
        )
    state.save(ctx["batch"], data)
    state.write_tracker(ctx["batch"], data)


def _set_gate_jobs(ctx, mapping, trees=None):
    """Record `steps.gates.jobs` and save the state."""
    data = state.load(ctx["batch"])
    if trees is None:
        state.set_step(data, "app", ctx["n"], "gates", jobs=dict(mapping))
    else:
        state.set_step(
            data, "app", ctx["n"], "gates",
            jobs=dict(mapping), trees=dict(trees),
        )
    state.save(ctx["batch"], data)
    state.write_tracker(ctx["batch"], data)


def _write_config_gates(root):
    """Write the default config plus one declared `unit` gate."""
    _write_config(
        root, verify_extra="[members.app.gates]\nunit = \"x\"\n"
    )


def _commit(ctx, *extra):
    return _run(
        ["commit", ctx["batch"], *extra, "--root", ctx["root"]]
    )


def _head(repo):
    return _git(repo, "rev-parse", "HEAD").strip()


def _names_only(repo):
    show = _git(
        repo, "show", "--name-only", "--pretty=format:", "HEAD"
    )
    return [line for line in show.splitlines() if line.strip()]


class CommitOkTest(unittest.TestCase):
    def test_b5b4_t1_ok(self):
        with temp_dir(prefix="pl-test-commit-t1-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            old_head = _head(repo)
            code, out, err = _commit(ctx, "-m", "do the thing")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            new_head = _head(repo)
            self.assertNotEqual(new_head, old_head)
            self.assertIn(new_head[:12], out)
            raw = _git(repo, "cat-file", "commit", "HEAD")
            self.assertEqual(raw.split("\n\n", 1)[1], "do the thing\n")
            self.assertEqual(
                _git(repo, "status", "--porcelain").strip(), ""
            )
            data = state.load(ctx["batch"])
            self.assertEqual(
                data["members"]["app"]["rounds"][0]["steps"]["commit"]["sha"],
                new_head,
            )
            self.assertEqual(_names_only(repo), ["a.py"])


class CommitUntrackedTest(unittest.TestCase):
    def test_b5b4_t2_untracked(self):
        with temp_dir(prefix="pl-test-commit-t2-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "b.py").write_text("y = 1\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "add b")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertIn("b.py", _names_only(repo))


class CommitHeadMovedTest(unittest.TestCase):
    def test_b5b4_t3_head_moved(self):
        with temp_dir(prefix="pl-test-commit-t3-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 9\n", encoding="utf-8", newline="\n")
            _git(repo, "add", "a.py")
            _git(repo, "commit", "-m", "sneaky")
            sneaky_head = _head(repo)
            code, out, err = _commit(ctx, "-m", "late change")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED HEAD moved after put", out)
            self.assertIn("commit: refused", out)
            self.assertEqual(_head(repo), sneaky_head)
            data = state.load(ctx["batch"])
            self.assertNotIn(
                "commit", data["members"]["app"]["rounds"][0]["steps"]
            )


class CommitVerifyTest(unittest.TestCase):
    def test_b5b4_t4_verify_missing(self):
        with temp_dir(prefix="pl-test-commit-t4a-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "no verify yet")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED verify has not run", out)
            self.assertIn("commit: refused", out)
            data = state.load(ctx["batch"])
            self.assertNotIn(
                "commit", data["members"]["app"]["rounds"][0]["steps"]
            )

    def test_b5b4_t4_verify_fail(self):
        with temp_dir(prefix="pl-test-commit-t4b-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx, outcome="fail")
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "verify failed")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED verify outcome is fail", out)
            self.assertIn("commit: refused", out)


class CommitGateNotRunTest(unittest.TestCase):
    def test_b5b4_t5_gate_not_run(self):
        with temp_dir(prefix="pl-test-commit-t5-") as tmp:
            ctx = _open_round(tmp)
            _write_config_gates(ctx["root"])
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            old_head = _head(repo)
            code, out, err = _commit(ctx, "-m", "gate missing")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED gate unit did not run", out)
            self.assertIn("commit: refused", out)
            self.assertEqual(_head(repo), old_head)


class CommitGateStatesTest(unittest.TestCase):
    def _ready(self, tmp):
        ctx = _open_round(tmp)
        _write_config_gates(ctx["root"])
        _set_verify_ok(ctx)
        _set_gate_jobs(ctx, {"unit": "j-unit-1"})
        (ctx["repo"] / "a.py").write_text(
            "x = 2\n", encoding="utf-8", newline="\n"
        )
        return ctx

    def test_b5b4_t6_gate_done_rc1(self):
        with temp_dir(prefix="pl-test-commit-t6a-") as tmp:
            ctx = self._ready(tmp)
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 1, ""),
            ):
                code, out, err = _commit(ctx, "-m", "gate rc1")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED gate unit: DONE rc 1", out)

    def test_b5b4_t6_gate_running(self):
        with temp_dir(prefix="pl-test-commit-t6b-") as tmp:
            ctx = self._ready(tmp)
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("RUNNING", None, ""),
            ):
                code, out, err = _commit(ctx, "-m", "gate running")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED gate unit: RUNNING rc -", out)

    def test_b5b4_t6_gate_died(self):
        with temp_dir(prefix="pl-test-commit-t6c-") as tmp:
            ctx = self._ready(tmp)
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DIED", None, "no process"),
            ):
                code, out, err = _commit(ctx, "-m", "gate died")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED gate unit: DIED rc -", out)

    def test_b5b4_t6_gate_unknown(self):
        with temp_dir(prefix="pl-test-commit-t6d-") as tmp:
            ctx = self._ready(tmp)
            with mock.patch.object(
                commit_mod.jobs, "state",
                side_effect=JobError("unknown job: j-unit-1"),
            ):
                code, out, err = _commit(ctx, "-m", "gate unknown")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED gate unit: unknown job: j-unit-1", out)

    def test_b5b4_t6_gate_done_ok(self):
        with temp_dir(prefix="pl-test-commit-t6e-") as tmp:
            ctx = self._ready(tmp)
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _commit(ctx, "-m", "gate green")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)


class CommitCleanTreeTest(unittest.TestCase):
    def test_b5b4_t7_nothing_to_commit(self):
        with temp_dir(prefix="pl-test-commit-t7-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            code, out, err = _commit(ctx, "-m", "no change")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED nothing to commit", out)
            self.assertIn("commit: refused", out)
            data = state.load(ctx["batch"])
            self.assertNotIn(
                "commit", data["members"]["app"]["rounds"][0]["steps"]
            )


class CommitManyRefusalsTest(unittest.TestCase):
    def test_b5b4_t8_several_refusals(self):
        with temp_dir(prefix="pl-test-commit-t8-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 9\n", encoding="utf-8", newline="\n")
            _git(repo, "add", "a.py")
            _git(repo, "commit", "-m", "sneaky")
            code, out, err = _commit(ctx, "-m", "late change")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED HEAD moved after put", out)
            self.assertIn("REFUSED verify has not run", out)
            self.assertIn("commit: refused", out)


class CommitHookTest(unittest.TestCase):
    def test_b5b4_t9_hook_rejects(self):
        with temp_dir(prefix="pl-test-commit-t9-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            hook = repo / ".git" / "hooks" / "pre-commit"
            hook.write_bytes(b"#!/bin/sh\nexit 1\n")
            try:
                mode = hook.stat().st_mode
                os.chmod(hook, mode | stat.S_IEXEC)
            except OSError:
                pass
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            old_head = _head(repo)
            code, out, err = _commit(ctx, "-m", "hooked")
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL commit:", out)
            self.assertIn("commit: fail", out)
            self.assertEqual(_head(repo), old_head)
            data = state.load(ctx["batch"])
            self.assertNotIn(
                "commit", data["members"]["app"]["rounds"][0]["steps"]
            )


class CommitLockAndCliTest(unittest.TestCase):
    def test_b5b4_t10_lock_busy(self):
        with temp_dir(prefix="pl-test-commit-t10a-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            old_head = _head(repo)
            with mock.patch.object(
                commit_mod.locks, "gate_lock",
                side_effect=locks.LockBusy(
                    "implementer running in this worktree"
                ),
            ):
                code, out, err = _commit(ctx, "-m", "locked")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED worktree busy", out)
            self.assertIn("commit: refused", out)
            self.assertEqual(_head(repo), old_head)

    def test_b5b4_t10_empty_message(self):
        with temp_dir(prefix="pl-test-commit-t10b-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            code, out, err = _commit(ctx, "-m", "  ")
            self.assertEqual(code, 2, out + err)
            self.assertIn("commit message is empty", err)

    def test_b5b4_t10_no_message_flag(self):
        with temp_dir(prefix="pl-test-commit-t10c-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            with self.assertRaises(SystemExit) as raised:
                cli.main(["commit", ctx["batch"], "--root", ctx["root"]])
            self.assertEqual(raised.exception.code, 2)

    def test_b5b4_t10_help_lists_commit(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["--help"])
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("commit", out.getvalue())


class CommitTreeTest(unittest.TestCase):
    def test_bl59_t6_commit_refuses_changed_after_verify(self):
        with temp_dir(prefix="pl-test-commit-bl59-t6-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            fp = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=fp)
            old_head = _head(repo)
            (repo / "a.py").write_text("x = 3\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "REFUSED verify ran on an older tree "
                "(changed after verify; run pl verify again)",
                out,
            )
            self.assertIn("commit: refused", out)
            self.assertEqual(_head(repo), old_head)

    def test_bl59_t7_commit_ok_when_tree_matches(self):
        with temp_dir(prefix="pl-test-commit-bl59-t7-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            fp = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=fp)
            code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)

    def test_bl59_t8_commit_refuses_gate_on_older_tree(self):
        with temp_dir(prefix="pl-test-commit-bl59-t8-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            fp = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=fp)
            _set_gate_jobs(ctx, {"unit": "j-unit-1"}, trees={"unit": "0" * 40})
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "REFUSED gate unit ran on an older tree "
                "(changed after the gate; run pl gate unit again)",
                out,
            )
            self.assertNotIn("verify ran on an older tree", out)

    def test_bl59_t9_commit_refuses_unreadable_fingerprint(self):
        with temp_dir(prefix="pl-test-commit-bl59-t9-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            _set_verify_ok(ctx, tree="f" * 40)
            with mock.patch.object(
                commit_mod.fingerprint, "tree_fingerprint",
                return_value=None,
            ):
                code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "REFUSED tree fingerprint unreadable "
                "(verify and gates cannot be checked)",
                out,
            )


if __name__ == "__main__":
    unittest.main()
