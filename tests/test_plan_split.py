"""Plan split coverage check (`pl plan split-check`, T1-T6)."""

import contextlib
import io
import unittest
from pathlib import Path

from packleader import cli
from packleader import plan
from tests.support import temp_dir


PARENT = """\
# Parent

## Sections
- S1: Core
- S2: Config
- S3: Docs

## File ownership
- S1: a.py, b.py
- S2: b.py
- S3: docs.md
"""


def _write(dirpath, name, text):
    path = Path(dirpath) / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(err):
            code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _run_check(parent, children):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(err):
            code = plan.split_check(parent, children)
    return code, out.getvalue(), err.getvalue()


class Bl54aT1OkThroughCliTest(unittest.TestCase):
    def test_bl54a_t1_ok_through_cli(self):
        with temp_dir(prefix="pl-test-bl54a-t1-") as tmp:
            parent = _write(tmp, "parent.md", PARENT)
            c1 = _write(
                tmp, "c1.md", "Parent: parent.md\nCovers: S1, S2\n\nbody\n"
            )
            c2 = _write(
                tmp, "c2.md", "Parent: parent.md\nCovers: S3\n\nbody\n"
            )
            code, out, err = _run_cli(
                ["plan", "split-check", parent, c1, c2]
            )
            self.assertEqual(code, 0)
            self.assertEqual(
                out, "COVERAGE: 3/3 sections (100%)\nSPLIT: ok\n"
            )
            self.assertEqual(err, "")


class Bl54aT2CoverageProblemsTest(unittest.TestCase):
    def test_bl54a_t2_coverage_problems(self):
        with temp_dir(prefix="pl-test-bl54a-t2-") as tmp:
            parent = _write(tmp, "parent.md", PARENT)
            c1 = _write(
                tmp, "c1.md", "Parent: parent.md\nCovers: S1, S2\n\nbody\n"
            )
            c2 = _write(
                tmp, "c2.md", "Parent: parent.md\nCovers: S2\n\nbody\n"
            )
            code, out, _err = _run_check(parent, [c1, c2])
            self.assertEqual(code, 1)
            self.assertEqual(
                out,
                "- S2: covered by 2 children (c1.md, c2.md)\n"
                "- S3: not covered by any child\n"
                "- file b.py: owned by children c1.md, c2.md\n"
                "COVERAGE: 2/3 sections (66%)\n"
                "SPLIT: fail 3 problems\n",
            )


class Bl54aT3ChildProblemsTest(unittest.TestCase):
    def test_bl54a_t3_child_problems(self):
        with temp_dir(prefix="pl-test-bl54a-t3-") as tmp:
            parent = _write(tmp, "parent.md", PARENT)
            _write(tmp, "elsewhere.md", "# other\n")
            nohead = _write(tmp, "nohead.md", "just text\n")
            other = _write(
                tmp,
                "other.md",
                "Parent: elsewhere.md\nCovers: S1, x9, S7\n\nbody\n",
            )
            code, out, _err = _run_check(parent, [nohead, other])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(
                lines[:7],
                [
                    "- nohead.md: no Parent: line",
                    "- nohead.md: no Covers: line",
                    "- other.md: Parent: elsewhere.md is not parent.md",
                    "- other.md: Covers: bad id x9",
                    "- other.md: covers unknown section S7",
                    "- S2: not covered by any child",
                    "- S3: not covered by any child",
                ],
            )
            self.assertEqual(lines[-2], "COVERAGE: 1/3 sections (33%)")
            self.assertEqual(lines[-1], "SPLIT: fail 7 problems")


class Bl54aT4FileOwnerSortedTest(unittest.TestCase):
    def test_bl54a_t4_file_owner_sorted(self):
        ownership_parent = (
            "# Parent\n"
            "\n"
            "## Sections\n"
            "- S1: Core\n"
            "- S2: Config\n"
            "- S3: Docs\n"
            "\n"
            "## File ownership\n"
            "- S1: z.py, a.py\n"
            "- S2: a.py, m.py\n"
            "- S3: m.py\n"
        )
        with temp_dir(prefix="pl-test-bl54a-t4a-") as tmp:
            parent = _write(tmp, "parent.md", ownership_parent)
            k1 = _write(
                tmp, "k1.md", "Parent: parent.md\nCovers: S1\n\nbody\n"
            )
            k2 = _write(
                tmp, "k2.md", "Parent: parent.md\nCovers: S2\n\nbody\n"
            )
            k3 = _write(
                tmp, "k3.md", "Parent: parent.md\nCovers: S3\n\nbody\n"
            )
            code, out, _err = _run_check(parent, [k1, k2, k3])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(
                lines[:2],
                [
                    "- file a.py: owned by children k1.md, k2.md",
                    "- file m.py: owned by children k2.md, k3.md",
                ],
            )
            self.assertEqual(lines[-2], "COVERAGE: 3/3 sections (100%)")
            self.assertEqual(lines[-1], "SPLIT: fail 2 problems")
        with temp_dir(prefix="pl-test-bl54a-t4b-") as tmp:
            parent = _write(tmp, "parent.md", ownership_parent)
            first = _write(
                tmp,
                "j1.md",
                "Parent: parent.md\nCovers: S1, S2\n\nbody\n",
            )
            second = _write(
                tmp, "j2.md", "Parent: parent.md\nCovers: S3\n\nbody\n"
            )
            code, out, _err = _run_check(parent, [first, second])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(
                lines,
                [
                    "- file m.py: owned by children j1.md, j2.md",
                    "COVERAGE: 3/3 sections (100%)",
                    "SPLIT: fail 1 problems",
                ],
            )


class Bl54aT5ParentProblemsTest(unittest.TestCase):
    def test_bl54a_t5_parent_problems(self):
        with temp_dir(prefix="pl-test-bl54a-t5a-") as tmp:
            parent = _write(tmp, "parent.md", "# Parent\n\n## Goal\nTBD\n")
            child = _write(
                tmp, "c.md", "Parent: parent.md\nCovers: S1\n\nbody\n"
            )
            code, out, _err = _run_check(parent, [child])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(
                lines[0], '- parent: no sections under "## Sections"'
            )
            self.assertEqual(lines[1], "- c.md: covers unknown section S1")
            self.assertIn("COVERAGE: 0/0 sections (0%)", lines)
        with temp_dir(prefix="pl-test-bl54a-t5b-") as tmp:
            dup_parent = (
                "# Parent\n"
                "\n"
                "## Sections\n"
                "- S1: A\n"
                "- S1: B\n"
                "\n"
                "## File ownership\n"
                "- S9: x.py\n"
            )
            parent = _write(tmp, "parent.md", dup_parent)
            child = _write(
                tmp, "c.md", "Parent: parent.md\nCovers: S1\n\nbody\n"
            )
            code, out, _err = _run_check(parent, [child])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(lines[0], "- parent: duplicate section S1")
            self.assertEqual(
                lines[1],
                "- parent: file ownership names unknown section S9",
            )


class Bl54aT6UnreadableFileTest(unittest.TestCase):
    def test_bl54a_t6_unreadable_file(self):
        with temp_dir(prefix="pl-test-bl54a-t6a-") as tmp:
            parent = _write(tmp, "parent.md", PARENT)
            missing_parent = str(Path(tmp) / "missing-parent.md")
            code, out, err = _run_check(missing_parent, [])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertEqual(
                err,
                "packleader: error: cannot read %s: FileNotFoundError\n"
                % missing_parent,
            )
        with temp_dir(prefix="pl-test-bl54a-t6b-") as tmp:
            parent = _write(tmp, "parent.md", PARENT)
            missing_child = str(Path(tmp) / "missing-child.md")
            code, out, err = _run_check(parent, [missing_child])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertEqual(
                err,
                "packleader: error: cannot read %s: FileNotFoundError\n"
                % missing_child,
            )
        with temp_dir(prefix="pl-test-bl54a-t6c-") as tmp:
            parent = _write(tmp, "parent.md", PARENT)
            bad_path = Path(tmp) / "bad.md"
            bad_path.write_bytes(b"\xff\xfe\x00bad")
            code, out, err = _run_check(parent, [str(bad_path)])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertEqual(
                err,
                "packleader: error: cannot read %s: UnicodeDecodeError\n"
                % str(bad_path),
            )


if __name__ == "__main__":
    unittest.main()
