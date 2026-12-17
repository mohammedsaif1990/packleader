"""BL-142a: pl plan new takes audit/NN-slug and NN-slug without doubling."""

import unittest
from pathlib import Path

from tests.support import temp_dir
from tests.test_plan_new import (
    ONE_MEMBER_TOML,
    _audit_names,
    _run_new,
    _write_pack,
)


class Bl142aTest(unittest.TestCase):
    def test_t1_bare_slug_with_number(self):
        with temp_dir(prefix="pl-test-bl142a-t1-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            (Path(tmp) / "audit" / "16-old").mkdir(parents=True)
            code, _out, err = _run_new(tmp, "17-unblock-b5")
            self.assertEqual(code, 0)
            self.assertEqual(
                _audit_names(tmp), ["16-old", "17-unblock-b5"]
            )
            self.assertIn("using unblock-b5", err)
            plan_text = (
                Path(tmp) / "audit" / "17-unblock-b5" / "plan.md"
            ).read_text(encoding="utf-8")
            self.assertIn("# Plan 17-unblock-b5", plan_text)

    def test_t2_audit_prefixed_slug(self):
        with temp_dir(prefix="pl-test-bl142a-t2-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            (Path(tmp) / "audit" / "12-old").mkdir(parents=True)
            code, _out, _err = _run_new(tmp, "audit/13-unblock-b2")
            self.assertEqual(code, 0)
            self.assertTrue(
                (Path(tmp) / "audit" / "13-unblock-b2").is_dir()
            )

    def test_t3_audit_prefix_strips_any_number(self):
        with temp_dir(prefix="pl-test-bl142a-t3-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, _err = _run_new(tmp, "audit/40-x/")
            self.assertEqual(code, 0)
            self.assertEqual(_audit_names(tmp), ["01-x"])

    def test_t4_large_leading_number_stays(self):
        with temp_dir(prefix="pl-test-bl142a-t4-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, _err = _run_new(tmp, "404-page")
            self.assertEqual(code, 0)
            self.assertEqual(_audit_names(tmp), ["01-404-page"])

    def test_t5_bad_slug_message(self):
        with temp_dir(prefix="pl-test-bl142a-t5-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, err = _run_new(tmp, "Bad_Slug")
            self.assertEqual(code, 2)
            self.assertIn(
                "give only the name, pl plan new makes audit/NN-<slug> itself",
                err,
            )

    def test_t6_number_without_name(self):
        with temp_dir(prefix="pl-test-bl142a-t6-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, err = _run_new(tmp, "1-")
            self.assertEqual(code, 2)
            self.assertIn("has no name after its number", err)
            self.assertEqual(_audit_names(tmp), [])


if __name__ == "__main__":
    unittest.main()
