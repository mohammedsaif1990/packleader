"""BL-167: a base run that shows no failed test is not red (Do 1)."""

import sys
import unittest

from packleader import verify as verify_mod
from packleader.jobs import JobState
from tests.support import temp_dir
from tests.test_remote_verify import (
    _cap_run,
    _open_remote,
    _patched_jobs,
    _patched_remote,
    _red_pairs,
    _step,
)
from tests.test_verify import (
    _add_test_file,
    _open_round,
    _verify,
    _write_config,
)

_NEW_TESTS = ["src/test/PinTest.kt", "tests/pin.test.js"]


class RedShownTest(unittest.TestCase):
    def test_bl167_t1_red_shown(self):
        for text in [
            "e: PinTest: (3, 9): Unresolved reference",
            "FAIL src/other.js",
            "not ok 3 - adds",
            "12 tests completed, 1 failed",
            "=== 2 failures ===",
            "ModuleNotFoundError: No module named 'x'",
            "code: ERR_MODULE_NOT_FOUND",
        ]:
            self.assertTrue(
                verify_mod._red_shown(text, _NEW_TESTS), text
            )
        for text in [
            "",
            "FAILED one build at a time: pid 7",
            "+ gradle test --tests PinTest",
            "> demo@1.0.0 test\n> node guard.js tests/pin.test.js",
            "$ node guard.js tests/pin.test.js",
            "12 passed, 0 failed",
            "MyPinTest2 waits",
        ]:
            self.assertFalse(
                verify_mod._red_shown(text, _NEW_TESTS), text
            )


def _round(tmp, script):
    ctx = _open_round(
        tmp,
        brief_text="# brief\n\n- T1 do the thing\n",
        report_text="Implemented;\ntest_alpha passes.\n",
    )
    _write_config(
        ctx["root"],
        test_cmd='"%s" -c "import sys; %s" {tests}'
        % (sys.executable, script),
    )
    (ctx["repo"] / "a.py").write_text(
        "x = 2\n", encoding="utf-8", newline="\n"
    )
    _add_test_file(ctx["repo"])
    return ctx


class LocalNotShownTest(unittest.TestCase):
    def test_bl167_t2_local_not_shown(self):
        with temp_dir(prefix="pl-test-bl167-t2-") as tmp:
            ctx = _round(
                tmp,
                "print('+ run', sys.argv[1]); "
                "print('FAILED one build at a time'); sys.exit(3)",
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL red-on-base not shown: test_cmd exited 3,", out
            )
            self.assertIn("  | FAILED one build at a time", out)
            self.assertIn("red-on-base: not shown (rc 3)", out)
            self.assertEqual(
                _step(ctx["batch"])["red_on_base"],
                {"rc": 3, "ok": False, "not_shown": True},
            )


class LocalNamesFileTest(unittest.TestCase):
    def test_bl167_t3_local_names_file_is_red(self):
        with temp_dir(prefix="pl-test-bl167-t3-") as tmp:
            ctx = _round(
                tmp,
                "print('cannot compile', sys.argv[1]); sys.exit(2)",
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 2)", out)


class RemoteNotShownTest(unittest.TestCase):
    def test_bl167_t4_remote_not_shown(self):
        with temp_dir(prefix="pl-test-bl167-t4a-") as tmp:
            root, batch = _open_remote(tmp)
            with _patched_remote(_red_pairs()), _patched_jobs(
                state_reply=JobState("DONE", 3, ""),
                output_text="FAILED one build at a time\n",
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL red-on-base not shown: test_cmd exited 3,", out
            )
            self.assertIn("red-on-base: not shown (rc 3)", out)

    def test_bl167_t4_remote_names_file_is_red(self):
        with temp_dir(prefix="pl-test-bl167-t4b-") as tmp:
            root, batch = _open_remote(tmp)
            with _patched_remote(_red_pairs()), _patched_jobs(
                state_reply=JobState("DONE", 3, ""),
                output_text="e: test_x: Unresolved reference\n",
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 3)", out)


if __name__ == "__main__":
    unittest.main()
