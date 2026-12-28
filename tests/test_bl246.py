"""BL-246: with `head_test` verify also runs the round's new tests on the round's own code."""

import subprocess
import sys
import unittest
from unittest import mock

from packleader import config, verify, verify_remote
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_verify import _add_test_file, _open_round, _run, _verify, _write_config

NEEDS_TWO = subprocess.list2cmdline(
    [sys.executable, "-c", "import sys; sys.exit(0 if open('a.py').read() == 'x = 2\\n' else '1 failed')"]
) + " {tests}"


class HeadTestTest(unittest.TestCase):
    def _round(self, tmp, value, extra="head_test = true\n"):
        ctx = _open_round(tmp, brief_text="# brief\n\n- T1 do the thing\n", report_text="Implemented; test_alpha passes.\n")
        _write_config(ctx["root"], extra, test_cmd=NEEDS_TWO)
        (ctx["repo"] / "a.py").write_text("x = %d\n" % value, encoding="utf-8", newline="\n")
        _add_test_file(ctx["repo"])
        return ctx

    def _stored(self, ctx):
        return state.load(ctx["batch"])["members"]["app"]["rounds"][0]["steps"]["verify"].get("head_test")

    def test_bl246_t1_new_tests_pass_on_the_round(self):
        with temp_dir(prefix="pl-test-bl246-t1-") as tmp:
            ctx = self._round(tmp, 2)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 1)\nnew tests on the round's code: ok (rc 0)\nverify: ok\n", out)
            self.assertEqual(self._stored(ctx), {"rc": 0, "ok": True})

    def test_bl246_t2_new_tests_that_fail_on_the_round_fail_it(self):
        with temp_dir(prefix="pl-test-bl246-t2-") as tmp:
            ctx = self._round(tmp, 3)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL new tests on the round's code: test_cmd exited 1\n", out)
            self.assertIn("  | 1 failed", out)
            self.assertEqual(self._stored(ctx), {"rc": 1, "ok": False})

    def test_bl246_t3_without_the_key_nothing_more_runs(self):
        with temp_dir(prefix="pl-test-bl246-t3-") as tmp:
            ctx = self._round(tmp, 3, extra="")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIsNone(self._stored(ctx))

    def test_bl246_t4_a_member_on_a_host_runs_them_there(self):
        for reply, want in (
            ((0, b"", False), (None, 0, [])),
            ((7, b"", False), ("new tests on the round's code: test_cmd could not run (rc 7, busy_rc)", 7, [])),
            ((None, b"", True), ("new tests on the round's code: timed out after 5 s (verify.red_timeout_s)", None, [])),
        ):
            with mock.patch.object(verify_remote, "host_run", return_value=reply) as run:
                self.assertEqual(verify._head_run("root", "box", "/srv/wt", "cmd", 5, 7), want)
            run.assert_called_once_with("root", "box", "/srv/wt", "cmd", 5, "verify-head")

    def test_bl246_t5_round_says_when_nothing_ran_them(self):
        with temp_dir(prefix="pl-test-bl246-t5-") as tmp:
            ctx = self._round(tmp, 2, extra="")
            out = _run(["round", ctx["batch"], "-m", "do the thing", "--root", ctx["root"]])[1]
            self.assertIn("HINT nothing runs the new tests on the round's own code: set members.app.gates, or members.app.head_test = true\n", out)

    def test_bl246_t6_the_key_is_checked(self):
        with temp_dir(prefix="pl-test-bl246-t6-") as tmp:
            _write_config(tmp, 'head_test = "yes"\n')
            self.assertEqual(config.load(tmp).errors, ["members.app.head_test: expected bool, got str"])
            _write_config(tmp, "head_test = true\n")
            self.assertEqual(config.load(tmp).errors, [])


if __name__ == "__main__":
    unittest.main()
