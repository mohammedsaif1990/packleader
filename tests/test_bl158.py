"""Fenced code is not read for cites (BL-158)."""

import unittest
from pathlib import Path

from packleader.judge import cites, gate
from tests.support import temp_dir
from tests.test_judge_gate import _clean_doc, _run_cli, _write_repo

FENCE = "\x60" * 3
TILDE = "~" * 3

MISSING = "missing_file" + ".py" + ":12"
A1 = "pkg/a" + ".txt:1"


class Bl158Test(unittest.TestCase):
    def test_t1_fenced_cite_is_not_checked(self):
        opener_variants = [
            FENCE,
            FENCE + "python",
            TILDE,
            "  " + FENCE,
        ]
        closer_variants = [
            FENCE,
            FENCE,
            TILDE,
            "  " + FENCE,
        ]
        for opener, closer in zip(opener_variants, closer_variants):
            with self.subTest(opener=opener):
                with temp_dir(prefix="pl-test-bl158-") as tmp:
                    _write_repo(tmp)
                    doc = (
                        opener
                        + "\nevidence = [\""
                        + MISSING
                        + " boom\"]\n"
                        + closer
                        + "\n"
                    )
                    problems, report = cites.scan(doc, [tmp])
                    self.assertEqual(problems, [])
                    self.assertEqual(report, "")

    def test_t2_line_numbers_and_bare_cite_file(self):
        with temp_dir(prefix="pl-test-bl158-") as tmp:
            _write_repo(tmp)
            doc = (
                A1
                + "\n"
                + FENCE
                + "\nx\ny\n"
                + FENCE
                + "\n:"
                + "9\n"
            )
            problems, _ = cites.scan(doc, [tmp])
            self.assertEqual(len(problems), 1)
            self.assertTrue(problems[0].startswith("line 6: "))
            self.assertIn("has no file name", problems[0])
        with temp_dir(prefix="pl-test-bl158-") as tmp:
            _write_repo(tmp)
            doc = (
                A1
                + "\n"
                + FENCE
                + "\nother/c"
                + ".txt:1\n"
                + FENCE
                + "\n:"
                + "2\n"
            )
            problems, report = cites.scan(doc, [tmp])
            self.assertEqual(problems, [])
            self.assertIn("--- pkg/a" + ".txt:2", report)
            self.assertNotIn("other/c" + ".txt", report)

    def test_t3_regression_guards(self):
        with temp_dir(prefix="pl-test-bl158-") as tmp:
            _write_repo(tmp)
            problems, _ = cites.scan(FENCE + "\n" + MISSING + "\n", [tmp])
            self.assertEqual(
                problems,
                ["missing_file" + ".py not found: cite it with its directory"],
            )
        with temp_dir(prefix="pl-test-bl158-") as tmp:
            _write_repo(tmp)
            problems, _ = cites.scan(
                "see \x60" + MISSING + "\x60 here\n", [tmp]
            )
            self.assertEqual(
                problems,
                ["missing_file" + ".py not found: cite it with its directory"],
            )
        self.assertEqual(
            cites.fenced_lines(["a", FENCE, "b", FENCE, "c", FENCE]),
            {1, 2, 3},
        )

    def test_t4_reported_failure_through_cli(self):
        with temp_dir(prefix="pl-test-bl158-") as tmp:
            _write_repo(tmp)
            path = Path(tmp) / "brief.md"
            path.write_text(
                _clean_doc()
                + FENCE
                + "\nevidence = [\""
                + MISSING
                + " boom\"]\n"
                + FENCE
                + "\n",
                encoding="utf-8",
            )
            code, out, _ = _run_cli(
                ["judge", "gate", str(path), "--root", tmp]
            )
            self.assertEqual(code, 0)
            self.assertIn("GATE: ok", out)
            code, _, _ = _run_cli(
                ["judge", "cites", str(path), "--root", tmp]
            )
            self.assertEqual(code, 0)

    def test_t5_prose_lines_keep_output(self):
        self.assertEqual(
            gate._prose_lines(
                ["a", FENCE, "b \x60x\x60", FENCE, "c \x60y\x60 d", TILDE]
            ),
            [(1, "a"), (5, "c  d"), (6, TILDE)],
        )


if __name__ == "__main__":
    unittest.main()
