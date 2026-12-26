"""The red run reads flutter results, and keeps the output it could not read (BL-223)."""

import sys
import unittest
from pathlib import Path

from packleader import verify
from tests.support import temp_dir
from tests.test_verify import _BASE_F, _ROUND_F, _open_round, _run, _verify, _write_config

SYNC = '"%s" -c "import sys; print(\'sync\'); sys.exit(1)" {tests}' % sys.executable
BRIEF = "# brief\n\n- T1 do the thing\n"


def _ctx(tmp, test_cmd):
    ctx = _open_round(tmp, brief_text=BRIEF, report_text="done\n", base_a=_BASE_F)
    _write_config(ctx["root"], test_cmd=test_cmd)
    (ctx["repo"] / "a.py").write_text(_ROUND_F, encoding="utf-8", newline="\n")
    test = ctx["repo"] / "tests" / "test_a.py"
    test.parent.mkdir(parents=True, exist_ok=True)
    test.write_text("def test_alpha():\n    assert True\n", encoding="utf-8", newline="\n")
    return ctx


class RedRunTest(unittest.TestCase):
    def test_bl223_t1_a_dart_reporter_line_with_a_failure_counts(self):
        for line in (
            "00:03 +12 -1: /w/test/a_test.dart: saves the card [E]",
            "00:05 +1 ~2 -7: Some tests failed.",
            "01:10 -2: loading [E]",
        ):
            self.assertTrue(verify._red_shown("sync\n%s\n" % line, []), line)
        for line in ("00:03 +12: All tests passed!", "00:03 +12 ~1: saves the card"):
            self.assertFalse(verify._red_shown("sync\n%s\n" % line, []), line)

    def test_bl223_t2_output_with_no_failed_test_is_kept(self):
        with temp_dir(prefix="pl-test-bl223-t2-") as tmp:
            ctx = _ctx(tmp, SYNC)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            kept = Path(ctx["batch"]) / "red_app_r1.out"
            self.assertEqual(kept.read_text(encoding="utf-8").strip(), "sync")
            self.assertIn("the red run's whole output is in %s" % kept, out)

    def test_bl223_t3_evidence_that_names_no_test_file_says_what_is_wanted(self):
        with temp_dir(prefix="pl-test-bl223-t3-") as tmp:
            ctx = _ctx(tmp, SYNC)
            evidence = Path(tmp) / "red.log"
            evidence.write_text("saves the card [E]\n", encoding="utf-8")
            code, out, err = _run(["verify", ctx["batch"], "--root", ctx["root"], "--red-evidence", str(evidence)])
            self.assertEqual(code, 1)
            self.assertIn("does not name test_a (its text must hold each of these words", out)


if __name__ == "__main__":
    unittest.main()
