"""BL-186: flag code the brief gives in full but the round copied with slips."""

import unittest

from packleader import verify_given
from tests.support import temp_dir
from tests.test_verify import _add_test_file, _open_round, _verify


CODE = (
    "def f(a):\n"
    "    b = a + 1\n"
    "    c = b * 2\n"
    "    d = c - 3\n"
    "    e = d / 4\n"
    "    return e\n"
)


def _brief(block, mark="```", language="python"):
    return "# brief\n\nWrite this file:\n\n%s%s\n%s%s\n" % (
        mark, language, block, mark,
    )


def _flags(brief, after, before=None):
    names = sorted(after)
    if before is None:
        before = {}
    return verify_given.flags(
        brief,
        names,
        lambda path: after.get(path),
        lambda path: before.get(path),
    )


class GivenTest(unittest.TestCase):
    def test_bl186_t1_verify_flags_a_slip(self):
        with temp_dir(prefix="pl-test-bl186-t1-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text=_brief(CODE) + "\n- T1 do the thing\n",
                report_text="Implemented; test_alpha passes.\n",
            )
            (ctx["repo"] / "a.py").write_text(
                CODE.replace("d = c - 3", "d = c - 8"),
                encoding="utf-8", newline="\n",
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "FLAG a.py: not as the brief gives it: 1 of 6 lines of "
                "the block at brief line 6 differ: line 9 `d = c - 3`",
                out,
            )

    def test_bl186_t2_exact_copy_and_other_indent(self):
        self.assertEqual(_flags(_brief(CODE), {"a.py": CODE}), [])
        deeper = "class A:\n" + "".join(
            "    " + line for line in CODE.splitlines(True)
        )
        self.assertEqual(_flags(_brief(CODE), {"a.py": deeper}), [])

    def test_bl186_t3_quote_of_old_code(self):
        after = {"a.py": CODE.replace("d = c - 3", "d = c - 8")}
        self.assertEqual(
            _flags(_brief(CODE), after, {"a.py": CODE}), [],
        )
        self.assertEqual(
            len(_flags(_brief(CODE), after, {"a.py": "x = 1\n"})), 1,
        )

    def test_bl186_t4_diff_block(self):
        block = (
            "@@ -1,2 +1,8 @@\n"
            " x = 1\n"
            + "".join("+" + line for line in CODE.splitlines(True))
            + " y = 1\n"
        )
        brief = _brief(block, language="diff")
        self.assertEqual(
            _flags(brief, {"a.py": "x = 1\n" + CODE}), [],
        )
        bad = "x = 1\n" + CODE.replace("c = b * 2", "c = b * 3")
        found = _flags(brief, {"a.py": bad})
        self.assertEqual(len(found), 1)
        self.assertIn("`c = b * 2`", found[0])

    def test_bl186_t5_left_out_short_and_unlike_blocks(self):
        lines = CODE.splitlines(True)
        dotted = lines[0] + lines[1] + "    ...\n" + lines[3] + lines[4] + lines[5]
        self.assertEqual(_flags(_brief(dotted), {"a.py": CODE}), [])
        short = "x = 1\ny = 2\nz = 3\n"
        self.assertEqual(
            _flags(_brief(short), {"a.py": "x = 1\ny = 9\nz = 3\n"}), [],
        )
        self.assertEqual(
            _flags(_brief(CODE), {"a.py": "import os\nprint(os.name)\n"}),
            [],
        )
        other = CODE.replace("def f", "def g")
        cut = CODE + "...\n" + other
        filed = CODE + "x = 1\n" + other
        self.assertEqual(_flags(_brief(cut), {"a.py": filed}), [])
        diffcut = "".join(
            "+" + line for line in cut.splitlines(True)
        )
        diffbrief = _brief("@@ -1 +1,13 @@\n" + diffcut, language="diff")
        self.assertEqual(_flags(diffbrief, {"a.py": filed}), [])

    def test_bl186_t6_nested_fence_and_long_list(self):
        inner = "```sh\none\ntwo\nthree\nfour\n```\n"
        brief = _brief(inner, mark="````", language="md")
        self.assertEqual(_flags(brief, {"a.py": inner}), [])
        block = "".join("line number %d\n" % i for i in range(20))
        bad = "".join(
            ("line nummer %d\n" % i if i in (3, 6, 9, 12, 15)
             else "line number %d\n" % i)
            for i in range(20)
        )
        found = _flags(_brief(block), {"a.py": bad})
        self.assertEqual(len(found), 1)
        self.assertIn("5 of 20 lines", found[0])
        self.assertTrue(found[0].endswith(" and 2 more"))

    def test_bl186_t7_line_put_in_between(self):
        with_extra = CODE.replace(
            "    e = d / 4", "    d += 1\n    e = d / 4",
        )
        found = _flags(_brief(CODE), {"a.py": with_extra})
        self.assertEqual(
            found,
            ["a.py: not as the brief gives it: other lines stand between "
             "the 6 lines of the block at brief line 6"],
        )

    def test_bl186_t8_block_by_indentation(self):
        after = {"a.py": CODE.replace("d = c - 3", "d = c - 8")}
        deeper = "".join(
            "      " + line for line in CODE.splitlines(True)
        )
        brief = "# brief\n\n- D1 these lines:\n\n" + deeper + "\n- D2 more\n"
        self.assertEqual(len(_flags(brief, after)), 1)
        lines = deeper.splitlines(True)
        with_blank = "".join(lines[:3]) + "\n" + "".join(lines[3:])
        brief_blank = (
            "# brief\n\n- D1 these lines:\n\n" + with_blank + "\n- D2 more\n"
        )
        self.assertEqual(len(_flags(brief_blank, after)), 1)
        brief_noblank = "# brief\n\n- D1 these lines:\n" + deeper + "\n- D2 more\n"
        self.assertEqual(_flags(brief_noblank, after), [])
        shallow = "".join(
            "  " + line for line in CODE.splitlines(True)
        )
        brief_shallow = (
            "# brief\n\n- D1 these lines:\n\n" + shallow + "\n- D2 more\n"
        )
        self.assertEqual(_flags(brief_shallow, after), [])
        found = _flags("# brief\n\n- D1 these lines:\n\n" + deeper, after)
        self.assertEqual(
            found,
            ["a.py: not as the brief gives it: 1 of 6 lines of the block "
             "at brief line 5 differ: line 8 `d = c - 3`"],
        )


if __name__ == "__main__":
    unittest.main()
