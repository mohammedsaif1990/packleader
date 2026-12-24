"""The gate skips fenced code in its wording check and takes a partial path that fits one file (BL-195)."""

import unittest
from pathlib import Path

from packleader.judge import cites, gate
from tests.support import temp_dir
from tests.test_judge_gate import _clean_doc, _write_repo

FENCE = "\x60" * 3


class T1WordingTest(unittest.TestCase):
    def test_bl195_t1_fenced_words_point_at_nothing(self):
        diff = FENCE + "diff\n-// mirrors the old list\n // mirroring its order\n" + FENCE + "\n"
        with temp_dir(prefix="pl-test-bl195-") as tmp:
            _write_repo(tmp)
            clean = _clean_doc()
            self.assertEqual(gate.check(clean + diff, [tmp]), [])
            split = clean + "It works the same\n" + diff + "way as before.\n"
            self.assertEqual(gate.check(split, [tmp]), [])
            problems = gate.check(clean + diff + "It mirrors the list.\n", [tmp])
        line = clean.count("\n") + 5
        self.assertEqual(
            problems,
            [
                'line %d: "mirrors " points at another rule instead of stating it; '
                "write the rule out" % line
            ],
        )


class T2PartialPathTest(unittest.TestCase):
    def test_bl195_t2_partial_path_that_fits_one_file(self):
        with temp_dir(prefix="pl-test-bl195-") as tmp:
            _write_repo(tmp)
            for name in ("b/c.txt", "./b/c.txt"):
                with self.subTest(name=name):
                    problems, report = cites.scan(name + ":1\n", [tmp])
                    self.assertEqual(problems, [])
                    self.assertIn("--- %s:1" % name, report)

    def test_bl195_t3_path_that_fits_no_file_or_several(self):
        with temp_dir(prefix="pl-test-bl195-") as tmp:
            _write_repo(tmp)
            for name in ("er/c.txt", "gone/c.txt"):
                with self.subTest(name=name):
                    problems, _report = cites.scan(name + ":1\n", [tmp])
                    self.assertEqual(
                        problems,
                        [
                            name + " is ambiguous: found as other/c.txt, pkg/b/c.txt; "
                            "cite it with its full path"
                        ],
                    )
            more = Path(tmp) / "web" / "b"
            more.mkdir(parents=True)
            (more / "c.txt").write_text("one\n", encoding="utf-8")
            problems, _report = cites.scan("b/c.txt:1\n", [tmp])
        self.assertEqual(
            problems,
            ["b/c.txt is ambiguous: found as pkg/b/c.txt, web/b/c.txt; cite it with its full path"],
        )


if __name__ == "__main__":
    unittest.main()
