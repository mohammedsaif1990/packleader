"""`pl rebase` re-records a round's base after a clean worktree rebase (BL-92)."""

import unittest

from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_commit import _head, _set_gate_jobs, _set_verify_ok
from tests.test_verify import _git, _open_round, _run


def _rebase(ctx):
    return _run(["rebase", ctx["batch"], "--root", str(ctx["root"])])


class RebaseTest(unittest.TestCase):
    def test_bl92_t1_rebase_records_new_base(self):
        with temp_dir(prefix="pl-test-rebase-t1-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            _set_gate_jobs(ctx, {"unit": "j1"})
            repo = ctx["repo"]
            (repo / "b.py").write_text("y = 1\n", encoding="utf-8", newline="\n")
            _git(repo, "add", "b.py")
            _git(repo, "commit", "-m", "main moved")
            new_head = _head(repo)
            code, out, err = _rebase(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("verify and gates cleared", out)
            data = state.load(ctx["batch"])
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["base_sha"], new_head)
            self.assertNotIn("verify", rnd["steps"])
            self.assertNotIn("gates", rnd["steps"])
            self.assertEqual(rnd["steps"]["rebase"]["to_sha"], new_head)

    def test_bl92_t2_same_head_is_noop(self):
        with temp_dir(prefix="pl-test-rebase-t2-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            code, out, err = _rebase(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("base already at HEAD", out)
            data = state.load(ctx["batch"])
            rnd = data["members"]["app"]["rounds"][0]
            self.assertIn("verify", rnd["steps"])

    def test_bl92_t3_unrelated_head_refused(self):
        with temp_dir(prefix="pl-test-rebase-t3-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            before = state.load(ctx["batch"])
            old_base = before["members"]["app"]["rounds"][0]["base_sha"]
            _git(repo, "checkout", "--orphan", "other")
            _git(repo, "commit", "-m", "other")
            code, out, err = _rebase(ctx)
            self.assertEqual(code, 2, out + err)
            self.assertIn("does not contain the round base", err)
            after = state.load(ctx["batch"])
            self.assertEqual(
                after["members"]["app"]["rounds"][0]["base_sha"], old_base
            )

    def test_bl92_t4_committed_round_refused(self):
        with temp_dir(prefix="pl-test-rebase-t4-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            data = state.load(ctx["batch"])
            state.set_step(data, "app", ctx["n"], "commit", sha="x")
            state.save(ctx["batch"], data)
            state.write_tracker(ctx["batch"], data)
            code, out, err = _rebase(ctx)
            self.assertEqual(code, 2, out + err)
            self.assertIn("already committed", err)

    def test_bl92_t5_then_commit_needs_verify(self):
        with temp_dir(prefix="pl-test-rebase-t5-") as tmp:
            ctx = _open_round(tmp)
            _set_verify_ok(ctx)
            _set_gate_jobs(ctx, {"unit": "j1"})
            repo = ctx["repo"]
            (repo / "b.py").write_text("y = 1\n", encoding="utf-8", newline="\n")
            _git(repo, "add", "b.py")
            _git(repo, "commit", "-m", "main moved")
            code, out, err = _rebase(ctx)
            self.assertEqual(code, 0, out + err)
            code, out, err = _run(
                [
                    "commit",
                    ctx["batch"],
                    "-m",
                    "m",
                    "--root",
                    str(ctx["root"]),
                ]
            )
            self.assertNotEqual(code, 0, out + err)
            self.assertIn("verify has not run", out)
            self.assertNotIn("HEAD moved", out)


if __name__ == "__main__":
    unittest.main()
