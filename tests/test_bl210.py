"""An added [REDACTED] that the brief does not hold is flagged (BL-210)."""

import unittest

from tests.support import temp_dir
from tests.test_verify import _add_test_file, _open_round, _verify


FLAG = "FLAG a.py: holds [REDACTED] that the brief does not"


def _out(tmp, brief):
    ctx = _open_round(tmp, brief_text=brief, report_text="Implemented; test_alpha passes.\n")
    (ctx["repo"] / "a.py").write_text('key = "[REDACTED]"\n', encoding="utf-8", newline="\n")
    _add_test_file(ctx["repo"])
    code, out, err = _verify(ctx)
    return code, out + err


class RedactedTest(unittest.TestCase):
    def test_bl210_t1_a_blanked_literal_is_flagged(self):
        with temp_dir(prefix="pl-test-bl210-t1-") as tmp:
            code, out = _out(tmp, "# brief\n\n- T1 set `key` in `a.py`\n")
            self.assertEqual(code, 0, out)
            self.assertIn(FLAG, out)

    def test_bl210_t2_the_brief_asks_for_the_word(self):
        with temp_dir(prefix="pl-test-bl210-t2a-") as tmp:
            code, out = _out(tmp, "# brief\n\n- T1 set `key` in `a.py` to `[REDACTED]`\n")
            self.assertEqual(code, 0, out)
            self.assertNotIn(FLAG, out)
        with temp_dir(prefix="pl-test-bl210-t2b-") as tmp:
            self.assertIn(FLAG, _out(tmp, "# brief\n\n- T1 set `key` in `a.py` to a key\n")[1])


if __name__ == "__main__":
    unittest.main()
