"""`pl verify` accepts test-only rounds and gate-proven fixes (BL-139a)."""

import sys
import unittest

from tests.support import temp_dir
from tests.test_verify import (
    _add_test_file,
    _open_round,
    _run,
    _verify,
    _write_config,
)

_ALWAYS_PASS_TEST_CMD = (
    '"%s" -c "import sys; sys.exit(0)" {tests}' % sys.executable
)

_T1_BRIEF = "# brief\n\n- T1 (Do 1): asserts `x`. Red on base: none (test-only fix).\n"


class NoRedBulletsTest(unittest.TestCase):
    def test_bl139a_t1_none_clause_skips_red(self):
        with temp_dir(prefix="pl-test-bl139a-t1-") as tmp:
            ctx = _open_round(
                tmp, brief_text=_T1_BRIEF, report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=_ALWAYS_PASS_TEST_CMD)
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "red-on-base: skipped (no test bullet expects red on base)",
                out,
            )
            self.assertTrue(out.endswith("verify: ok\n"), out)

    def test_bl139a_t2_regression_guard_skips_red(self):
        with temp_dir(prefix="pl-test-bl139a-t2-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text=(
                    "# brief\n\n- T1 (Do 1): Regression guard (passes on base):"
                    " asserts `x`.\n"
                ),
                report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=_ALWAYS_PASS_TEST_CMD)
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "red-on-base: skipped (no test bullet expects red on base)",
                out,
            )
            self.assertTrue(out.endswith("verify: ok\n"), out)

    def test_bl139a_t3_gate_proof_needs_no_test_file(self):
        with temp_dir(prefix="pl-test-bl139a-t3-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text=(
                    "# brief\n\n- T1 (Do 1): proven by gate guide; asserts `x`.\n"
                ),
                report_text="done\n",
            )
            _write_config(
                ctx["root"],
                verify_extra='[members.app.gates]\nguide = "x"\n',
                test_cmd=_ALWAYS_PASS_TEST_CMD,
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("no test file changed", out)
            self.assertIn(
                "red-on-base: skipped (no test bullet expects red on base)",
                out,
            )
            self.assertTrue(out.endswith("verify: ok\n"), out)

    def test_bl139a_t4_undeclared_gate_is_no_proof(self):
        with temp_dir(prefix="pl-test-bl139a-t4-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text=(
                    "# brief\n\n- T1 (Do 1): proven by gate guide; asserts `x`.\n"
                ),
                report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=_ALWAYS_PASS_TEST_CMD)
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL brief has test bullets but no test file changed", out
            )

    def test_bl139a_t5_mixed_brief_still_runs_red(self):
        with temp_dir(prefix="pl-test-bl139a-t5-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text=(
                    "# brief\n\n- T1 (Do 1): asserts `x`. Red on base: none.\n"
                    "- T2 (Do 1): asserts `y`. Red on base: fails today.\n"
                ),
                report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=_ALWAYS_PASS_TEST_CMD)
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn("new tests pass on base", out)

    def test_bl139a_t6_no_red_allowed_when_none_red(self):
        with temp_dir(prefix="pl-test-bl139a-t6-") as tmp:
            ctx = _open_round(
                tmp, brief_text=_T1_BRIEF, report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=_ALWAYS_PASS_TEST_CMD)
            _add_test_file(ctx["repo"])
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"], "--no-red"]
            )
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("--no-red refused", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)


if __name__ == "__main__":
    unittest.main()
