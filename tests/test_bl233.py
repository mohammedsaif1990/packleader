"""A range of Do numbers covers every step inside it (BL-233)."""

import unittest

from packleader import verify
from packleader.judge import gate
from tests.test_judge_gate import _clean_doc

STEPS = "2. and this\n3. and that\n"


def _missing(mention):
    doc = _clean_doc().replace("(Do 1)", mention) + STEPS
    return [problem[:4] for problem in gate.check(doc, ["."]) if "has no test" in problem]


class DoRangeTest(unittest.TestCase):
    def test_bl233_t1_a_range_in_a_bullet_covers_every_step(self):
        self.assertEqual(_missing("(Do 1-3)"), [])
        self.assertEqual(_missing("(Do 1 to Do 3)"), [])

    def test_bl233_t2_a_range_in_a_no_test_line_covers_every_step(self):
        doc = _clean_doc() + STEPS + "4. and more\nNo test: Do 2-4 because they are documentation.\n"
        self.assertEqual([p for p in gate.check(doc, ["."]) if "has no test" in p], [])

    def test_bl233_t3_a_step_outside_the_range_is_still_missing(self):
        self.assertEqual(_missing("(Do 1-2)"), ["Do 3"])

    def test_bl233_t4_the_text_outside_do_is_left_alone(self):
        self.assertEqual(gate.spread_do("lines 10-12 (Do 1, 3-5 and 7)"), "lines 10-12 (Do 1, 3, 4, 5 and 7)")
        self.assertEqual(gate.spread_do("Do 3-1, Do 2 - 900"), "Do 3-1, Do 2 - 900")

    def test_bl233_t5_red_evidence_is_waived_for_the_middle_of_a_range(self):
        brief = (
            "## Tests\n- T1 (Do 1): asserts `x`. Red on base: yes.\n"
            "## Do\n1. a\n2. change `tests/test_b.py`\n3. c\nNo test: Do 1-3 because it is test code.\n"
        )
        self.assertEqual(
            verify._evidence_files(brief, ["tests/test_a.py", "tests/test_b.py"]), ["tests/test_a.py"]
        )


if __name__ == "__main__":
    unittest.main()
