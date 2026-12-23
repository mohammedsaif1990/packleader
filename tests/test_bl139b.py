"""BL-139b `busy_rc`: a busy-guard exit code is not red (Do 1, Do 2)."""

import sys
import unittest

from packleader import config
from packleader.jobs import JobState
from tests.support import temp_dir
from tests.test_config import _minimal_data
from tests.test_remote_verify import (
    _cap_run,
    _open_remote,
    _patched_jobs,
    _patched_remote,
    _red_pairs,
)
from tests.test_verify import (
    _add_test_file,
    _open_round,
    _verify,
    _write_config,
)

busy3 = '"%s" -c "import sys; sys.exit(3)" {tests}' % sys.executable

_BRIEF = "# brief\n\n- T1 do the thing\n"
_REPORT = "Implemented; test_alpha passes.\n"


class BusyRcConfigTest(unittest.TestCase):
    def test_bl139b_t1_busy_rc_validation(self):
        data = _minimal_data()
        data["members"]["api"]["busy_rc"] = 3
        errors, warnings = config.validate(data)
        self.assertEqual(
            [text for text in errors if "busy_rc" in text], [], errors
        )
        self.assertEqual(
            [text for text in warnings if "busy_rc" in text], [], warnings
        )
        for bad in (0, 256, True, "3"):
            data = _minimal_data()
            data["members"]["api"]["busy_rc"] = bad
            errors, _warnings = config.validate(data)
            self.assertTrue(
                any(
                    text.startswith(
                        "members.api.busy_rc: expected int 1-255"
                    )
                    for text in errors
                ),
                errors,
            )


class BusyRcLocalTest(unittest.TestCase):
    def test_bl139b_t2_busy_rc_on_base_is_not_run(self):
        with temp_dir(prefix="pl-test-bl139b-t2-") as tmp:
            ctx = _open_round(
                tmp, brief_text=_BRIEF, report_text=_REPORT,
            )
            _write_config(
                ctx["root"], verify_extra="busy_rc = 3\n", test_cmd=busy3
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL red-on-base not run: "
                "test_cmd exited 3, the member's busy_rc",
                out,
            )
            self.assertIn("red-on-base: not run (rc 3, busy_rc)", out)
            self.assertNotIn("red-on-base: ok", out)

    def test_bl139b_t3_other_rc_is_still_red(self):
        with temp_dir(prefix="pl-test-bl139b-t3-") as tmp:
            ctx = _open_round(
                tmp, brief_text=_BRIEF, report_text=_REPORT,
            )
            _write_config(ctx["root"], verify_extra="busy_rc = 3\n")
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 1)", out)

    def test_bl139b_t4_unset_busy_rc_is_not_shown(self):
        with temp_dir(prefix="pl-test-bl139b-t4-") as tmp:
            ctx = _open_round(
                tmp, brief_text=_BRIEF, report_text=_REPORT,
            )
            _write_config(ctx["root"], test_cmd=busy3)
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn("red-on-base: not shown (rc 3)", out)


class BusyRcRemoteTest(unittest.TestCase):
    def test_bl139b_t5_remote_busy_rc_is_not_run(self):
        with temp_dir(prefix="pl-test-bl139b-t5-") as tmp:
            root, batch = _open_remote(tmp, verify_extra="busy_rc = 3")
            with _patched_remote(_red_pairs()), _patched_jobs(
                state_reply=JobState("DONE", 3, "")
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "red-on-base not run: test_cmd exited 3", out
            )


if __name__ == "__main__":
    unittest.main()
