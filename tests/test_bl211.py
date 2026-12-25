"""BL-211: a piece of quoted code is not a file cite."""

import os
import unittest

from packleader.judge import cites
from tests.support import temp_dir


def at(name, line):
    return "%s:%d" % (name, line)


class QuotedCodeTest(unittest.TestCase):
    def setUp(self):
        tmp = temp_dir(prefix="pl-test-bl211-")
        self.root = tmp.__enter__()
        self.addCleanup(tmp.__exit__, None, None, None)
        with open(os.path.join(self.root, "real.py"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("one\ntwo\n")

    def problems(self, doc):
        return cites.scan(doc, [self.root])[0]

    def test_bl211_t1_the_tail_of_a_placeholder_is_not_a_cite(self):
        self.assertEqual(self.problems('The anchor is `path = "%%%s" %% name`.' % at("s.ts", 12)), [])

    def test_bl211_t2_a_quoted_name_in_inline_code_is_not_a_cite(self):
        self.assertEqual(self.problems('Change `self.assertIn("%s", out)` to the new text.' % at("nag.py", 12)), [])

    def test_bl211_t3_a_cite_after_quoted_code_keeps_the_file_before_it(self):
        doc = 'See %s, not `"%s"`, and :2 too.' % (at("real.py", 1), at("gone.py", 4))
        self.assertEqual(self.problems(doc), [])

    def test_bl211_t4_a_missing_file_outside_quotes_is_still_reported(self):
        self.assertEqual(self.problems("See `%s`." % at("gone.py", 4)), ["gone.py" + cites.MISSING_NAME])

    def test_bl211_t5_a_quoted_cite_of_a_real_file_is_still_checked(self):
        found = self.problems('See "%s".' % at("real.py", 9))
        self.assertEqual(len(found), 1)
        self.assertIn("beyond end of file", found[0])


if __name__ == "__main__":
    unittest.main()
