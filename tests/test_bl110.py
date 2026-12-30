"""BL-110 part a: brief gate accepts the wordings people really write."""

import unittest
from pathlib import Path

from packleader.judge import cites, gate
from tests.support import temp_dir


def _clean_doc():
    return """\
## Inventory
### Functions changed
| function | callers (grep count) |
| `alpha` | grep count 2 |
### Siblings
| sibling | note |
| beta | left |
### Registration
gamma is listed under the demo panel.
### Edges
| edge | note |
| delta | covered |
### Harness
| test | helper |
| T1 | temp dir helper |
### State readers
none stored.
### Tests pinning today
none.
## Tests
- T1 asserts `alpha` works. Red on base: yes, missing module. (Do 1)
## Do
1. do it
"""


def _replace_body(doc, name, new_body):
    lines = doc.splitlines()
    out = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("### ") and lines[i][len("### "):] == name:
            out.append(lines[i])
            i += 1
            while (
                i < len(lines)
                and not lines[i].startswith("### ")
                and not lines[i].startswith("## ")
            ):
                i += 1
            out.extend(new_body)
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out) + "\n"


def _write_bl110_files(root):
    (Path(root) / "a.txt").write_text(
        "one\ntwo\nthree\nfour\nfive\n", encoding="utf-8"
    )
    (Path(root) / "b.txt").write_text(
        "one\ntwo\nthree\n", encoding="utf-8"
    )


class Bl110Test(unittest.TestCase):
    def test_bl110_t1_rg_line_with_hits_passes(self):
        doc = _replace_body(
            _clean_doc(),
            "Functions changed",
            ['`rg -n "alpha" packleader`', "-> 6 hits"],
        )
        self.assertEqual(gate.check(doc, ["."]), [])

    def test_bl110_t2_no_grep_still_refused(self):
        doc = _replace_body(
            _clean_doc(),
            "Functions changed",
            ["| `alpha` | touched today |"],
        )
        self.assertIn(
            "Inventory ### Functions changed shows no grep or count: "
            "callers must come from a grep, for example "
            '- `f`: `grep -rn "f(" src`: 3 hits, the definition and 2 calls',
            gate.check(doc, ["."]),
        )

    def test_bl110_t3_no_test_note_as_bullet(self):
        base = _clean_doc() + "2. run it\n"
        variants = [
            "- No test: Do 2 because it is docs\n",
            "* No test: Do 2 because it is docs\n",
            "  - No test: Do 2 because it is docs\n",
        ]
        for extra in variants:
            with self.subTest(extra=extra):
                self.assertEqual(gate.check(base + extra, ["."]), [])

    def test_bl110_t4_cite_list_checks_every_number(self):
        with temp_dir(prefix="pl-test-bl110-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan("a.txt:2,9\n", [tmp])
        self.assertEqual(
            problems, ["a.txt:9 beyond end of file (5 lines)"]
        )
        self.assertIn("--- a.txt:2", report.splitlines())
        self.assertIn("--- a.txt:9", report.splitlines())

    def test_bl110_t5_backtick_closed_file_name(self):
        with temp_dir(prefix="pl-test-bl110-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan("a.txt:1\n`b.txt`:4\n", [tmp])
        self.assertEqual(
            problems, ["b.txt:4 beyond end of file (3 lines)"]
        )

    def test_bl110_t6_comma_space_is_not_a_list(self):
        with temp_dir(prefix="pl-test-bl110-") as tmp:
            _write_bl110_files(tmp)
            problems, report = cites.scan("a.txt:2, 9 files\n", [tmp])
        self.assertEqual(problems, [])
        self.assertIn("--- a.txt:2", report.splitlines())
        self.assertNotIn("--- a.txt:9", report.splitlines())


if __name__ == "__main__":
    unittest.main()
