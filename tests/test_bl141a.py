"""BL-141a gate prose check (Do 1, Do 2)."""

import unittest
from pathlib import Path

from packleader.judge import gate
from tests.test_judge_gate import _clean_doc

WORD = "TB" + "D"
CODE = "if " + "None in items:"
FENCE = "\x60" * 3


def opens(doc):
    return [p for p in gate.check(doc, ["."]) if "open question" in p]


class Bl141aTest(unittest.TestCase):
    def test_t1_backtick_fence_skipped(self):
        doc = _clean_doc() + FENCE + "python\n" + CODE + "\n    pass\n" + FENCE + "\n"
        self.assertEqual(opens(doc), [])

    def test_t2_tilde_fence_skipped(self):
        doc = _clean_doc() + "~~~python\n" + CODE + "\n    pass\n" + "~~~\n"
        self.assertEqual(opens(doc), [])

    def test_t3_inline_span_skipped(self):
        doc = _clean_doc() + "The check \x60" + CODE + "\x60 stays.\n"
        self.assertEqual(opens(doc), [])

    def test_t4_line_and_words_named(self):
        doc = _clean_doc() + FENCE + "\ncode\n" + FENCE + "\nA note marked " + WORD + " here.\n"
        num = doc.splitlines().index("A note marked " + WORD + " here.") + 1
        self.assertEqual(
            opens(doc),
            ['line %d: open question "%s" (TB-D / find out / if none-style wording): settle it before judging' % (num, WORD)],
        )

    def test_t5_one_per_line(self):
        ASK = "find " + "out which"
        doc = _clean_doc() + "First " + WORD + ".\n" + "Then " + ASK + " one.\n"
        found = opens(doc)
        self.assertEqual(len(found), 2)
        self.assertIn('"%s"' % WORD, found[0])
        self.assertIn('"%s"' % ASK, found[1])

    def test_t6_unclosed_fence_is_prose(self):
        doc = _clean_doc() + FENCE + "\nA note marked " + WORD + "\n"
        found = opens(doc)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("line "))

    def test_t7_gate_suite_keeps_inputs(self):
        word = "TB" + "D"
        doc = (
            _clean_doc()
            + "## Also\n"
            + "Move this item into place.\n"
            + "A note marked " + word + " for later.\n"
        )
        problems = gate.check(doc, ["."])
        self.assertEqual(len(problems), 2)
        self.assertIn('"## Also" section: rewrite the item in place', problems)
        num = doc.splitlines().index("A note marked " + word + " for later.") + 1
        self.assertIn(
            'line %d: open question "%s" (TB-D / find out / if none-style wording): settle it before judging' % (num, word),
            problems,
        )
        text = Path("tests/test_judge_gate.py").read_text(encoding="utf-8")
        self.assertIn("def has_open(problems):", text)
        self.assertIn("line %d: open question", text)
        self.assertIn("self.assertEqual(len(problems), 2)", text)


if __name__ == "__main__":
    unittest.main()
