"""A hunk of a briefed diff is checked with the lines it keeps between its changes (BL-215)."""

import unittest

from tests.test_bl186 import _brief, _flags


DIFF = (
    "@@ -1,7 +1,7 @@\n"
    " def total(items):\n"
    "-    out = 0\n"
    "+    out = 1\n"
    "     seen = set()\n"
    "     for item in items:\n"
    "         seen.add(item)\n"
    "-    return out\n"
    "+    return out + len(seen)\n"
    " # end\n"
)

AFTER = (
    "def total(items):\n"
    "    out = 1\n"
    "    seen = set()\n"
    "    for item in items:\n"
    "        seen.add(item)\n"
    "    return out + len(seen)\n"
)


def _found(after, diff=DIFF, indent=""):
    block = "".join(indent + line for line in diff.splitlines(True))
    return _flags(_brief(block, language="diff"), {"a.py": after})


class HunkTest(unittest.TestCase):
    def test_bl215_t1_a_dropped_kept_line_is_flagged(self):
        found = _found(AFTER.replace("    seen = set()\n", ""))
        self.assertEqual(len(found), 1)
        self.assertIn("`seen = set()`", found[0])
        marked = DIFF.replace("+    out = 1\n", "\\ No newline at end of file\n+    out = 1\n")
        self.assertEqual(len(_found(AFTER.replace("    seen = set()\n", ""), diff=marked)), 1)

    def test_bl215_t2_the_same_at_any_indent(self):
        self.assertEqual(_found(AFTER, indent="      "), [])
        cut = AFTER.replace("    seen = set()\n", "")
        self.assertEqual(len(_found(cut, indent="      ")), 1)
        self.assertEqual(_found(AFTER), [])

    def test_bl215_t3_a_removed_line_left_in_is_flagged(self):
        found = _found(AFTER.replace("    out = 1\n", "    out = 1\n    out = 0\n"))
        self.assertEqual(len(found), 1)
        self.assertIn("other lines stand between", found[0])

    def test_bl215_t4_two_files_and_a_left_out_line(self):
        head = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
        tail = "--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        self.assertEqual(_found(AFTER, diff=head + DIFF + tail), [])
        first = "".join("+a%d = %d\n" % (n, n) for n in range(5))
        last = "".join("+b%d = %d\n" % (n, n) for n in range(5))
        after = first.replace("+", "") + "x = 1\n" + last.replace("+", "")
        self.assertEqual(_found(after, diff="@@ -1 +1,12 @@\n" + first + " ...\n" + last), [])
        dropped = AFTER.replace("    seen = set()\n", "")
        self.assertEqual(len(_found(dropped, diff=head + DIFF + tail)), 1)


if __name__ == "__main__":
    unittest.main()
