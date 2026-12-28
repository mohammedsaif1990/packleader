"""BL-244, BL-245: the red run's time limit is a setting, and a base that does not compile can be the red."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import config, settings, verify
from tests.support import temp_dir
from tests.test_config import _minimal_data
from tests.test_verify import _add_test_file, _open_round, _verify, _write_config

_REPORT = "Implemented; test_alpha passes.\n"
_BRIEF = "# brief\n\n- T1 (Do 1) `test_alpha`. Red on base: %s.\n"
_COMPILER = "import sys; print('e: (3, 5) Unresolved reference'); sys.exit(1)"


class RedLimitTest(unittest.TestCase):
    def test_bl244_t1_the_limit_is_a_checked_setting(self):
        self.assertEqual(settings.find("verify.red_timeout_s").default, 1800)
        for value, good in ((1, True), (7200, True), (0, False), (True, False), ("60", False)):
            data = _minimal_data()
            data["verify"] = {"red_timeout_s": value}
            errors, warnings = config.validate(data)
            said = [text for text in errors + warnings if "red_timeout_s" in text]
            self.assertEqual(said, [] if good else ["verify.red_timeout_s: expected integer 1 or more"], value)

    def test_bl244_t2_the_red_run_gets_the_limit_and_names_the_setting(self):
        with temp_dir(prefix="pl-test-bl244-t2-") as tmp:
            ctx = _open_round(tmp, brief_text=_BRIEF % "it fails", report_text=_REPORT)
            _write_config(ctx["root"])
            path = Path(ctx["root"]) / ".packleader" / "product.toml"
            with open(path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write("\n[verify]\nred_timeout_s = 7\n")
            _add_test_file(ctx["repo"])
            with mock.patch.object(verify, "_run_red", return_value=(None, b"", True)) as run:
                code, out, err = _verify(ctx)
        self.assertEqual(run.call_args[0][2], 7)
        self.assertEqual(code, 1, out + err)
        self.assertIn("timed out after 7 s", out)
        self.assertIn("verify.red_timeout_s", out)

    def _compile_run(self, clause, code):
        with temp_dir(prefix="pl-test-bl244-c-") as tmp:
            ctx = _open_round(tmp, brief_text=_BRIEF % clause, report_text=_REPORT)
            command = subprocess.list2cmdline([sys.executable, "-c", code]) + " {tests}"
            _write_config(ctx["root"], test_cmd=command)
            _add_test_file(ctx["repo"])
            return _verify(ctx)

    def test_bl244_t3_a_named_compile_failure_is_red(self):
        code, out, err = self._compile_run("the file does not compile", _COMPILER)
        self.assertEqual(code, 0, out + err)
        self.assertIn("red-on-base: ok (rc 1)", out)

    def test_bl244_t4_a_compile_failure_nobody_named_is_not_red(self):
        code, out, err = self._compile_run("the value is wrong", _COMPILER)
        self.assertEqual(code, 1, out + err)
        self.assertIn("red-on-base: not shown (rc 1)", out)

    def test_bl244_t5_a_run_without_a_compiler_error_is_not_red(self):
        code, out, err = self._compile_run("the file does not compile", "import sys; print('error: no route'); print('$ x a.c: error: b'); sys.exit(1)")
        self.assertEqual(code, 1, out + err)
        self.assertIn("red-on-base: not shown (rc 1)", out)


if __name__ == "__main__":
    unittest.main()
