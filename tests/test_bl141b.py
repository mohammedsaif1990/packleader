"""BL-141b: gate flags a Do list that names only test files."""

import unittest

from packleader.judge import gate
from tests.test_judge_gate import _clean_doc

MSG = "## Do changes only test files"

EXPECTED = (
    '## Do changes only test files; if that is intended '
    'write "test-only round" in the brief, '
    "else add the Do item that changes the production code"
)


def with_do(text):
    return _clean_doc().replace("1. do it\n", text)


def flagged(doc):
    return any(p.startswith(MSG) for p in gate.check(doc, ["."]))


class Bl141bTest(unittest.TestCase):
    def test_bl141b_t1_only_tests_flagged(self):
        doc = with_do("1. add `tests/test_x.py`\n")
        self.assertTrue(flagged(doc))
        self.assertEqual(gate.check(doc, ["."]), [EXPECTED])

    def test_bl141b_t2_test_forms_flagged(self):
        tokens = [
            "`tests/test_x.py`",
            "`web/__tests__/a.mjs`",
            "`lib/foo.test.js`",
            "`src/a_test.go`",
            "`spec/a.rb`",
            "`test_a.py`",
            "`tests\\test_a.py`",
        ]
        for token in tokens:
            with self.subTest(token=token):
                self.assertTrue(flagged(with_do("1. add " + token + "\n")))

    def test_bl141b_t3_production_or_prose_not_flagged(self):
        docs = [
            with_do("1. add `tests/test_x.py` and change `packleader/a.py`\n"),
            with_do("1. change `docs/manual.md`\n"),
            with_do("1. run it\n"),
            with_do("1. add `tests.test_x`\n"),
        ]
        for doc in docs:
            with self.subTest(doc=doc):
                self.assertFalse(flagged(doc))

    def test_bl141b_t4_test_only_statement_silences(self):
        base = with_do("1. add `tests/test_x.py`\n")
        self.assertFalse(flagged(base + "This is a test-only round.\n"))
        self.assertFalse(flagged(base + "This is tests only.\n"))


if __name__ == "__main__":
    unittest.main()
