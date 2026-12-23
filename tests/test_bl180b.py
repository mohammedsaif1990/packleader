"""`pl verify` proves the tests of earlier rounds not committed yet (BL-180b)."""

import unittest
from pathlib import Path

from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_verify import (
    _add_test_file,
    _git,
    _open_round,
    _run,
    _write_config,
)

RED = "# brief\n\n- T1 (Do 1): asserts `x`. Red on base: there is no x.\n"
GUARD = (
    "# brief\n\n- T1 (Do 1): asserts `x`. "
    "Regression guard (passes on base).\n"
)
HINT = (
    "HINT the red run is for round 1: not committed yet, "
    "and its tests must be red on base"
)
SKIP = "red-on-base: skipped (no test bullet expects red on base)"


def _open_first(tmp, brief):
    """Open round 1 with report `done` and add the test file."""
    ctx = _open_round(tmp, brief_text=brief, report_text="done\n")
    _add_test_file(ctx["repo"])
    return ctx


def _add_round(ctx, brief):
    """Add the next round on the same worktree with base HEAD now."""
    repo = ctx["repo"]
    base = _git(repo, "rev-parse", "HEAD").strip()
    data = state.load(ctx["batch"])
    n = state.add_round(
        data, "app", brief="brief.md", brief_sha1="x",
        worktree=str(repo), branch="wt", base_sha=base,
    )
    state.set_step(
        data, "app", n, "put",
        dest=".packleader/run/brief_app_r%d.md" % n,
    )
    state.set_step(data, "app", n, "implement")
    state.save(ctx["batch"], data)
    state.write_tracker(ctx["batch"], data)
    run_dir = Path(str(repo)) / ".packleader" / "run"
    (run_dir / ("brief_app_r%d.md" % n)).write_text(
        brief, encoding="utf-8", newline="\n"
    )
    (run_dir / ("report_app_r%d.md" % n)).write_text(
        "done\n", encoding="utf-8", newline="\n"
    )
    return n


def _verify_lines(ctx, *extra):
    """Run `pl verify`; return (code, lines, out, err)."""
    code, out, err = _run(
        ["verify", ctx["batch"], "--root", ctx["root"], *extra]
    )
    return code, out.splitlines(), out, err


class EarlierRoundsTest(unittest.TestCase):
    def test_t1_tests_of_an_uncommitted_round_are_proven(self):
        with temp_dir(prefix="pl-test-bl180b-t1-") as tmp:
            ctx = _open_first(tmp, RED)
            _add_round(ctx, GUARD)
            code, lines, out, err = _verify_lines(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertEqual(lines[-3:], [HINT, "red-on-base: ok (rc 1)", "verify: ok"])
            _write_config(ctx["root"], test_cmd="git --version {tests}")
            code, lines, out, err = _verify_lines(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertEqual(lines[-1], "verify: fail")

    def test_t2_what_needs_no_proof_is_left_out(self):
        with self.subTest(case="proven"):
            with temp_dir(prefix="pl-test-bl180b-t2a-") as tmp:
                ctx = _open_first(tmp, RED)
                code, out, err = _run(
                    ["verify", ctx["batch"], "--root", ctx["root"],
                     "--round", "1"]
                )
                self.assertEqual(code, 0, out + err)
                self.assertIn("red-on-base: ok (rc 1)", out)
                _add_round(ctx, GUARD)
                code, lines, out, err = _verify_lines(ctx)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(lines[-2:], [SKIP, "verify: ok"])
        with self.subTest(case="guard"):
            with temp_dir(prefix="pl-test-bl180b-t2b-") as tmp:
                ctx = _open_first(tmp, GUARD)
                _add_round(ctx, GUARD)
                code, lines, out, err = _verify_lines(ctx)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(lines[-2:], [SKIP, "verify: ok"])
        with self.subTest(case="no-implement"):
            with temp_dir(prefix="pl-test-bl180b-t2c-") as tmp:
                ctx = _open_round(
                    tmp, brief_text=RED, report_text="done\n",
                    implement=False,
                )
                _add_test_file(ctx["repo"])
                _add_round(ctx, GUARD)
                code, lines, out, err = _verify_lines(ctx)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(lines[-2:], [SKIP, "verify: ok"])

    def test_t3_a_commit_ends_the_search_and_a_rebase_does_not(self):
        with temp_dir(prefix="pl-test-bl180b-t3-") as tmp:
            ctx = _open_first(tmp, RED)
            _add_round(ctx, GUARD)
            _git(ctx["repo"], "commit", "--allow-empty", "-m", "empty")
            code, out, err = _run(
                ["rebase", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            code, lines, out, err = _verify_lines(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(HINT, lines)
            _git(ctx["repo"], "add", "-A")
            _git(ctx["repo"], "commit", "-m", "all")
            _add_round(ctx, GUARD)
            test_b = Path(str(ctx["repo"])) / "tests" / "test_b.py"
            test_b.write_text(
                "def test_beta():\n    assert True\n",
                encoding="utf-8", newline="\n",
            )
            code, lines, out, err = _verify_lines(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertEqual(lines[-2:], [SKIP, "verify: ok"])
            self.assertNotIn(HINT, lines)

    def test_t4_no_red_is_refused_and_evidence_is_taken(self):
        with temp_dir(prefix="pl-test-bl180b-t4-") as tmp:
            ctx = _open_first(tmp, RED)
            _add_round(ctx, GUARD)
            code, lines, out, err = _verify_lines(ctx, "--no-red")
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL --no-red refused: the brief of round 1, "
                "not committed yet, has test bullets; "
                "pass --red-evidence FILE when the tests run "
                "outside test_cmd",
                out,
            )
            red = Path(tmp) / "red.txt"
            red.write_text(
                "FAILED tests/test_a.py\n", encoding="utf-8", newline="\n"
            )
            code, lines, out, err = _verify_lines(
                ctx, "--red-evidence", str(red)
            )
            self.assertEqual(code, 0, out + err)
            self.assertTrue(
                any(
                    line.startswith("red-on-base: ok (evidence")
                    for line in lines
                ),
                out,
            )
            self.assertEqual(lines[-1], "verify: ok")


if __name__ == "__main__":
    unittest.main()
