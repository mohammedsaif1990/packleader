"""BL-178: bold test bullets are read by the judge gate and verify."""

import unittest

from packleader import plan
from packleader.judge import gate
from tests.support import temp_dir
from tests.test_judge_gate import _clean_doc
from tests.test_verify import _open_round, _verify


FIRST = "- T1 asserts `alpha` works. Red on base: yes, missing module. (Do 1)"


def _problems(*bullets):
    doc = _clean_doc().replace(FIRST, "\n".join(bullets))
    return gate.check(doc, ["."])


MISSING_CLAUSE = (
    'test T2 has no "Red on base:" clause (a test that passes on base on purpose '
    'says "Regression guard (passes on base)" instead)'
)

UNREAD_LINE = (
    'line %d is not read as a test: a test bullet starts with "- T1" (or "- **T1")'
)


class BulletTest(unittest.TestCase):
    def test_bold_bullets_are_tests(self):
        bullets = [
            "- **T1** asserts `alpha` works. Red on base: yes. (Do 1)",
            "- **T1 (Do 1)**: asserts `alpha` works. Red on base: yes.",
            "- **T1b (Do 1): asserts `alpha`.** Regression guard (passes on base).",
        ]
        for bullet in bullets:
            with self.subTest(bullet=bullet):
                self.assertEqual(_problems(bullet), [])

    def test_missing_clause_names_both_wordings(self):
        bullets = [
            "- T2 checks `z`. (Do 1)",
            "- **T2** checks `z`. (Do 1)",
        ]
        for bullet in bullets:
            with self.subTest(bullet=bullet):
                self.assertEqual(_problems(FIRST, bullet), [MISSING_CLAUSE])

    def test_unread_list_line_is_named(self):
        variants = [
            "- Test (Do 1): checks output.",
            "* T2 (Do 1): checks output.",
            "2. The new cases (Do 1).",
        ]
        for variant in variants:
            with self.subTest(line=variant):
                doc = _clean_doc().replace(FIRST, FIRST + "\n" + variant)
                num = doc.splitlines().index(variant) + 1
                self.assertEqual(_problems(FIRST, variant), [UNREAD_LINE % num])

    def test_other_lines_stay_silent(self):
        variants = [
            "- helper note",
            "see (Do 1)",
            "  - part of T1 (Do 1)",
        ]
        for variant in variants:
            with self.subTest(line=variant):
                self.assertEqual(_problems(FIRST, variant), [])
        with self.subTest(line="- a remark (Do 1)"):
            doc = _clean_doc() + "- a remark (Do 1)\n"
            self.assertEqual(gate.check(doc, ["."]), [])


class PlanHeadingTest(unittest.TestCase):
    def test_goal_heading_with_a_remark(self):
        good = [
            "## Goal",
            "## Goal (one sentence)",
            "## goal:",
            "## Goal (short):",
        ]
        for heading in good:
            with self.subTest(heading=heading):
                text = (
                    "# P\n\n" + heading + "\nShip it.\n\n"
                    "## Constraints (hard)\nNo downtime.\n"
                )
                self.assertEqual(
                    plan.parent_context(text), ("Ship it.", "No downtime.")
                )
        bad = [
            "## Goals",
            "## Goal of the plan",
            "### Goal",
        ]
        for heading in bad:
            with self.subTest(heading=heading):
                text = (
                    "# P\n\n" + heading + "\nShip it.\n\n"
                    "## Constraints (hard)\nNo downtime.\n"
                )
                self.assertIsNone(plan.parent_context(text))

    def test_split_headings_with_a_remark(self):
        suffixes = ["", " (draft)", ":", " (draft):"]
        for suffix in suffixes:
            with self.subTest(suffix=suffix):
                lines = [
                    "# P",
                    "",
                    "## Sections" + suffix,
                    "- S1: the first",
                    "",
                    "## File ownership" + suffix,
                    "- S1: a.py, b.py",
                    "",
                ]
                self.assertEqual(plan._parent_sections(lines), ["S1"])
                self.assertEqual(
                    plan._parent_ownership(lines), [("S1", ["a.py", "b.py"])]
                )


class VerifyTest(unittest.TestCase):
    def test_bold_bullets_need_a_changed_test_file(self):
        with temp_dir(prefix="pl-test-bl178-t6-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- **T1** do the thing\n",
                report_text="done\n",
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL brief has test bullets but no test file changed", out
            )


if __name__ == "__main__":
    unittest.main()
