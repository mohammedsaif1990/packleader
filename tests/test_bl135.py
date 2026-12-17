"""BL-135: pl judge gate and pl judge cites take --cite-root DIR."""

import unittest
from pathlib import Path

from tests.support import temp_dir
from tests.test_bl123 import _write_lines
from tests.test_judge_gate import _run_cli


def _setup(tmp, doc_lines):
    main = Path(tmp) / "main"
    other = Path(tmp) / "other"
    main.mkdir(parents=True, exist_ok=True)
    (other / "pkg").mkdir(parents=True, exist_ok=True)
    _write_lines(main / "a.txt", 3)
    _write_lines(other / "pkg" / "b.txt", 5)
    doc = Path(tmp) / "doc.md"
    doc.write_text("\n".join(doc_lines) + "\n", encoding="utf-8")
    return main, other, doc


class CiteRootGateCitesTest(unittest.TestCase):
    def test_t1_cites_cite_root_resolves_other_checkout(self):
        with temp_dir(prefix="pl-test-bl135-") as tmp:
            main, other, doc = _setup(tmp, ["a.txt:2", "pkg/b.txt:4"])
            code, out, _ = _run_cli(
                ["judge", "cites", str(doc), "--root", str(main),
                 "--cite-root", str(other)]
            )
        self.assertEqual(code, 0)
        self.assertIn("--- a.txt:2", out)
        self.assertIn("--- pkg/b.txt:4", out)

    def test_t2_cites_cite_root_file_is_not_a_directory(self):
        with temp_dir(prefix="pl-test-bl135-") as tmp:
            main, _, doc = _setup(tmp, ["a.txt:2", "pkg/b.txt:4"])
            code, _, err = _run_cli(
                ["judge", "cites", str(doc), "--root", str(main),
                 "--cite-root", str(main / "a.txt")]
            )
        self.assertEqual(code, 2)
        self.assertIn("--cite-root", err)
        self.assertIn("is not a directory", err)

    def test_t3_gate_cite_root_resolves_other_checkout(self):
        with temp_dir(prefix="pl-test-bl135-") as tmp:
            main, other, doc = _setup(tmp, ["pkg/b.txt:4"])
            code, out, _ = _run_cli(
                ["judge", "gate", str(doc), "--root", str(main),
                 "--cite-root", str(other)]
            )
        self.assertNotEqual(code, 2)
        for line in out.splitlines():
            self.assertFalse(
                "pkg/b.txt" in line and "not found" in line,
                "cite still unresolved: %r" % line,
            )

    def test_t4_gate_cite_root_missing_is_not_a_directory(self):
        with temp_dir(prefix="pl-test-bl135-") as tmp:
            main, _, doc = _setup(tmp, ["pkg/b.txt:4"])
            code, _, err = _run_cli(
                ["judge", "gate", str(doc), "--root", str(main),
                 "--cite-root", str(main / "nope")]
            )
        self.assertEqual(code, 2)
        self.assertIn("is not a directory", err)


if __name__ == "__main__":
    unittest.main()
