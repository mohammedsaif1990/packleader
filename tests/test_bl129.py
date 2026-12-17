"""BL-129a round 1: a :N glued to another word is not a cite (T1-T4)."""

import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir


def _write_a(tmp):
    Path(tmp, "a.txt").write_text("\n".join(["one", "two", "three"]) + "\n", encoding="utf-8")


class GluedNumberTest(unittest.TestCase):
    def test_bl129_t1_unknown_suffix_is_not_a_cite(self):
        with temp_dir(prefix="pl-test-bl129-") as tmp:
            _write_a(tmp)
            problems, report = cites.scan("a.txt:1 and run.lua:12\n", [tmp])
        self.assertEqual(problems, [])
        self.assertFalse(
            [line for line in report.splitlines() if line.startswith("--- a.txt:12")]
        )

    def test_bl129_t2_host_port_and_time_are_not_cites(self):
        with temp_dir(prefix="pl-test-bl129-") as tmp:
            _write_a(tmp)
            problems, _report = cites.scan("a.txt:1, see db.local:80 at 09:24\n", [tmp])
        self.assertEqual(problems, [])

    def test_bl129_t3_bare_cites_still_bind(self):
        with temp_dir(prefix="pl-test-bl129-") as tmp:
            _write_a(tmp)
            problems, report = cites.scan("a.txt:1\n:2\n(:3)\n", [tmp])
        self.assertEqual(problems, [])
        self.assertIn("--- a.txt:2", report)
        self.assertIn("--- a.txt:3", report)

    def test_bl129_t4_skipped_match_keeps_last_named_file(self):
        with temp_dir(prefix="pl-test-bl129-") as tmp:
            _write_a(tmp)
            problems, report = cites.scan("a.txt:1 then x.lua:2 then :3\n", [tmp])
        self.assertEqual(problems, [])
        self.assertIn("--- a.txt:3", report)
        self.assertNotIn("--- a.txt:2", report.splitlines())


if __name__ == "__main__":
    unittest.main()
