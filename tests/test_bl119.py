"""BL-119: gate, verify, commit and rebase refuse a FAILED or RUNNING implement."""

import unittest
from unittest import mock

from packleader import gate as gate_mod
from packleader.pipeline import rounds, state
from tests.support import temp_dir
from tests.test_commit import _write_config_gates
from tests.test_verify import _open_round, _run


def _set_implement(ctx, **fields):
    """Record the implement step with `fields` and save the state."""
    data = state.load(ctx["batch"])
    state.set_step(data, "app", ctx["n"], "implement", **fields)
    state.save(ctx["batch"], data)
    state.write_tracker(ctx["batch"], data)


class Bl119Test(unittest.TestCase):
    def test_bl119_t1_failed_round_refused_by_all_four(self):
        with temp_dir(prefix="pl-test-bl119-") as tmp:
            ctx = _open_round(tmp)
            _write_config_gates(ctx["root"])
            _set_implement(
                ctx, outcome="FAILED", job="j-0",
                detail="muse timed out",
            )
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("the implement step FAILED", err)
            self.assertIn("run pl implement again to retry it", err)
            self.assertIn("round 1 of app", err)
            code, out, err = _run(
                ["commit", ctx["batch"], "-m", "x",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("the implement step FAILED", err)
            self.assertIn("run pl implement again to retry it", err)
            self.assertIn("round 1 of app", err)
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("the implement step FAILED", err)
            self.assertIn("run pl implement again to retry it", err)
            self.assertIn("round 1 of app", err)
            with mock.patch.object(
                gate_mod.jobs, "start"
            ) as started:
                code, out, err = _run(
                    ["gate", ctx["batch"], "unit",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 2, out + err)
            self.assertIn("the implement step FAILED", err)
            self.assertIn("run pl implement again to retry it", err)
            self.assertIn("round 1 of app", err)
            self.assertEqual(started.call_count, 0)

    def test_bl119_t2_running_round_refused(self):
        with temp_dir(prefix="pl-test-bl119-") as tmp:
            ctx = _open_round(tmp)
            _set_implement(ctx, outcome="RUNNING", job="j-7")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn(
                "the implement step is still RUNNING (job j-7); "
                "wait for it to end",
                err,
            )
            code, out, err = _run(
                ["commit", ctx["batch"], "-m", "x",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("still RUNNING", err)
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("still RUNNING", err)
        with temp_dir(prefix="pl-test-bl119-") as tmp:
            ctx = _open_round(tmp)
            _set_implement(ctx, outcome="RUNNING")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("still RUNNING; wait for it to end", err)
            self.assertNotIn("(job", err)

    def test_bl119_t3_done_or_no_outcome_passes_and_missing_text_unchanged(self):
        self.assertEqual(
            rounds.implement_refusal({}, 1, "app"),
            "round 1 of app has no implement; run pl implement first",
        )
        self.assertIsNone(rounds.implement_refusal({"implement": {}}, 1, "app"))
        self.assertIsNone(
            rounds.implement_refusal(
                {"implement": {"outcome": "DONE"}}, 1, "app"
            )
        )
        self.assertIsNone(
            rounds.implement_refusal({"implement": "x"}, 1, "app")
        )
        with temp_dir(prefix="pl-test-bl119-") as tmp:
            ctx = _open_round(tmp)
            _set_implement(ctx, outcome="DONE")
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("implement step", err)

    def test_bl119_t4_retried_round_passes_again(self):
        with temp_dir(prefix="pl-test-bl119-") as tmp:
            ctx = _open_round(tmp)
            _set_implement(ctx, outcome="FAILED", job="j-0")
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("the implement step FAILED", err)
            _set_implement(ctx, outcome="DONE", job="j-1")
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
