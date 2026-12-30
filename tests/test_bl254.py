"""BL-254: a facts line about several tests is no test, and the Inventory refusal shows an accepted line."""

import unittest

from packleader.judge import gate
from tests.test_judge_gate import _clean_doc, _replace_body


class SeveralTestsTest(unittest.TestCase):
    def test_bl254_t1_a_fact_about_several_tests_is_no_test(self):
        for line in (
            "- T1, T7 and T11 of the file stay",
            "- T2 and T3 stay",
            "- **T4** to **T6** stay",
            "- T2/T3 stay",
            "- T2-T9 stay",
        ):
            with self.subTest(line=line):
                doc = _clean_doc().replace("## Inventory", line + "\n\n## Inventory", 1)
                self.assertIn(line, doc)
                self.assertEqual(gate.check(doc, ["."]), [])

    def test_bl254_t2_one_test_or_the_tests_section_still_counts(self):
        ids = lambda *lines: [bid for bid, _text in gate._bullets(list(lines))]
        self.assertEqual(ids("- T2 checks T3 too", "- T4 and the rest"), ["T2", "T4"])
        self.assertEqual(ids("- T1, T2 (Do 1)"), ["T1"])
        self.assertEqual(ids("- T5, T6 stay", "## Tests", "- T1, T2 (Do 1)", "## Done", "- T7, T8 stay"), ["T1"])


class InventoryExampleTest(unittest.TestCase):
    def test_bl254_t3_the_example_line_is_accepted(self):
        body = lambda line: _replace_body(_clean_doc(), "Functions changed", [line])
        found = gate.check(body("- `f`: 1 definition and 2 calls"), ["."])
        self.assertEqual(len(found), 1, found)
        example = found[0].split("for example ")[1]
        self.assertEqual(gate.check(body(example), ["."]), [])


if __name__ == "__main__":
    unittest.main()
