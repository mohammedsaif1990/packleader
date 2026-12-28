"""BL-250: a line that the round removed next to the lines it had to replace is flagged."""

import unittest

from packleader import verify_given
from tests.support import temp_dir
from tests.test_verify import _add_test_file, _open_round, _verify

OLD = "one = 1\ntotal = 0\nstep = 2\nlast = 9\n"


def _beside(brief, hunk, added=(b"step = 3",)):
    changed = {"lib/a.py": {"binary": False, "added": 1, "removed": hunk[1], "added_lines": list(added)}}
    return verify_given.beside(brief, changed, {"lib/a.py": [hunk]}, lambda path: OLD)


class BesideTest(unittest.TestCase):
    def test_bl250_t1_verify_flags_the_neighbour(self):
        with temp_dir(prefix="pl-test-bl250-") as tmp:
            brief = "# brief\n\nIn `a.py` replace lines 1 to 1.\n\n- T1 do the thing\n"
            ctx = _open_round(tmp, brief_text=brief, report_text="Implemented; test_alpha passes.\n", base_a=OLD)
            text = OLD.replace("one = 1\ntotal = 0\n", "one = 2\n")
            (ctx["repo"] / "a.py").write_text(text, encoding="utf-8", newline="\n")
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
        self.assertEqual(code, 0, out + err)
        self.assertIn("FLAG a.py: removed next to the lines the brief names, and not quoted there: line 2 `total = 0`", out)

    def test_bl250_t2_every_way_to_name_a_line_counts(self):
        want = ["lib/a.py: removed next to the lines the brief names, and not quoted there: line 2 `total = 0`"]
        for words in ("`lib/a.py" + ":3`", "`a.py`: replace lines 3 to 3", "`a.py`: line 3 becomes", "`a.py`, lines 3-3"):
            self.assertEqual(_beside(words, (2, 2)), want, words)

    def test_bl250_t3_a_named_quoted_or_kept_line_is_no_slip(self):
        self.assertEqual(_beside("`a.py`: replace lines 2 to 3", (2, 2)), [])
        self.assertEqual(_beside("`a.py`: line 3 goes, and `total = 0` with it", (2, 2)), [])
        self.assertEqual(_beside("`a.py`: line 3 becomes", (2, 2), (b"  total = 0", b"step = 3")), [])
        self.assertEqual(_beside("`a.py`: line 3 becomes", (3, 1)), [])
        self.assertEqual(_beside("`b.py`: line 3 becomes", (2, 2)), [])
        self.assertEqual(_beside("`a.py`: line 3 goes, with the whole file", (1, 4)), [])


if __name__ == "__main__":
    unittest.main()
