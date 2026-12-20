"""BL-161: brief skeleton states the Do item limit (T1-T3)."""

import unittest
from pathlib import Path

from packleader.judge import gate
from tests.support import temp_dir
from tests.test_plan_new import ONE_MEMBER_TOML, _run_new, _write_pack


class Bl161DoLimitTest(unittest.TestCase):
    def test_t1_default_limit_line(self):
        with temp_dir(prefix="pl-test-bl161-t1-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, _err = _run_new(tmp, "login-fix")
            self.assertEqual(code, 0)
            text = (
                Path(tmp) / "audit" / "01-login-fix" / "brief_app_r1.md"
            ).read_text(encoding="utf-8")
            self.assertNotIn("{max_items}", text)
            lines = text.splitlines()
            idx = lines.index("## Do")
            self.assertEqual(
                lines[idx + 1],
                "At most 5 Do items ([judge] max_items in product.toml); "
                "a plan that needs more is split.",
            )
            self.assertTrue(lines[idx + 2].startswith("1. "))

    def test_t2_configured_limit_line(self):
        with temp_dir(prefix="pl-test-bl161-t2-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML + "\n[judge]\nmax_items = 3\n")
            code, _out, _err = _run_new(tmp, "login-fix")
            self.assertEqual(code, 0)
            text = (
                Path(tmp) / "audit" / "01-login-fix" / "brief_app_r1.md"
            ).read_text(encoding="utf-8")
            self.assertIn(
                "At most 3 Do items ([judge] max_items in product.toml)",
                text,
            )

    def test_t3_prose_line_is_not_an_item(self):
        with temp_dir(prefix="pl-test-bl161-t3-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, _err = _run_new(tmp, "login-fix")
            self.assertEqual(code, 0)
            text = (
                Path(tmp) / "audit" / "01-login-fix" / "brief_app_r1.md"
            ).read_text(encoding="utf-8")
            filled = gate.OPEN_QUESTION_RE.sub("x", text)
            problems = gate.check(gate.document(filled), [tmp])
            self.assertFalse(
                any("## Do has" in item for item in problems)
            )


if __name__ == "__main__":
    unittest.main()
