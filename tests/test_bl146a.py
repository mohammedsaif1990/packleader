"""BL-146a: a bare :NNN cite past the end of its file says it was bare."""

import unittest

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_bl110 import _write_bl110_files


class Bl146aTest(unittest.TestCase):
    def test_bl146a_t1_bare_beyond_end_names_doc_line(self):
        doc = "Read a.txt:1 first.\nThen see :9 there.\n"
        with temp_dir(prefix="pl-test-bl146a-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan(doc, [tmp])
        self.assertEqual(
            problems,
            ["line 2: :9 has no file name, so it was read as a.txt:9, which is beyond end of file (5 lines); name the file"],
        )

    def test_bl146a_t2_bare_list_beyond_end_names_doc_line(self):
        doc = "Read a.txt:1 first.\n\nThen see :2,9 there.\n"
        with temp_dir(prefix="pl-test-bl146a-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan(doc, [tmp])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("line 3: :9 has no file name"))

    def test_bl146a_t3_bare_in_range_gives_no_problem(self):
        doc = "Read a.txt:1 first.\nThen see :4 there.\n"
        with temp_dir(prefix="pl-test-bl146a-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan(doc, [tmp])
        self.assertEqual(problems, [])
        self.assertIn("--- a.txt:4", report.splitlines())

    def test_bl146a_t4_named_beyond_end_keeps_old_text(self):
        doc = "Read a.txt:9 first.\n"
        with temp_dir(prefix="pl-test-bl146a-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan(doc, [tmp])
        self.assertEqual(problems, ["a.txt:9 beyond end of file (5 lines)"])


if __name__ == "__main__":
    unittest.main()
