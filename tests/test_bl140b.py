"""BL-140b round 1: gate names the folders cites were read from (T1-T6)."""

import os
import shutil
import subprocess
import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_bl123 import _write_lines
from tests.test_judge_gate import _clean_doc, _run_cli


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


def _setup(tmp):
    main = Path(tmp) / "main"
    wt = Path(tmp) / "wt"
    main.mkdir(parents=True, exist_ok=True)
    wt.mkdir(parents=True, exist_ok=True)
    for repo in (main, wt):
        subprocess.run(
            ["git", "init", "-q", str(repo)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    _write_lines(main / "a.txt", 3)
    (wt / "pkg").mkdir(parents=True, exist_ok=True)
    _write_lines(wt / "pkg" / "new.txt", 5)
    subprocess.run(
        ["git", "add", "pkg/new.txt"],
        cwd=str(wt),
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return (main, wt)


@needs_git
class Bl140bGateTreeTest(unittest.TestCase):
    def test_t1_cites_read_from_names_root(self):
        with temp_dir(prefix="pl-test-bl140b-") as tmp:
            main, wt = _setup(tmp)
            doc = wt / "brief.md"
            doc.write_text(_clean_doc() + "pkg/new.txt:4\n", encoding="utf-8")
            code, out, _err = _run_cli(
                ["judge", "gate", str(doc), "--root", str(main)]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "cites read from: %s" % os.path.realpath(str(main)),
                out.splitlines(),
            )

    def test_t2_note_names_brief_tree(self):
        with temp_dir(prefix="pl-test-bl140b-") as tmp:
            main, wt = _setup(tmp)
            doc = wt / "brief.md"
            doc.write_text(_clean_doc() + "pkg/new.txt:4\n", encoding="utf-8")
            code, out, _err = _run_cli(
                ["judge", "gate", str(doc), "--root", str(main)]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "lies in the git tree %s," % os.path.realpath(str(wt)),
                out,
            )
            self.assertIn(
                "run again with --root %s" % os.path.realpath(str(wt)),
                out,
            )
            self.assertEqual(out.splitlines()[-1], "GATE: fail 1 problems")

    def test_t3_ok_when_root_is_brief_tree(self):
        with temp_dir(prefix="pl-test-bl140b-") as tmp:
            main, wt = _setup(tmp)
            doc = wt / "brief.md"
            doc.write_text(_clean_doc() + "pkg/new.txt:4\n", encoding="utf-8")
            code, out, _err = _run_cli(
                ["judge", "gate", str(doc), "--root", str(wt)]
            )
            self.assertEqual(code, 0)
            self.assertEqual(out, "GATE: ok\n")

    def test_t4_no_note_when_brief_tree_is_read(self):
        with temp_dir(prefix="pl-test-bl140b-") as tmp:
            main, wt = _setup(tmp)
            doc = wt / "brief.md"
            doc.write_text(_clean_doc() + "pkg/new.txt:9\n", encoding="utf-8")
            code, out, _err = _run_cli(
                ["judge", "gate", str(doc), "--root", str(wt)]
            )
            self.assertEqual(code, 1)
            self.assertIn("beyond end of file (5 lines)", out)
            self.assertIn(
                "cites read from: %s" % os.path.realpath(str(wt)),
                out.splitlines(),
            )
            self.assertNotIn("lies in the git tree", out)

    def test_t5_doc_tree_direct(self):
        with temp_dir(prefix="pl-test-bl140b-") as tmp:
            main, wt = _setup(tmp)
            doc = str(wt / "brief.md")
            Path(doc).write_text("pkg/new.txt:4\n", encoding="utf-8")
            self.assertEqual(
                cites.doc_tree(
                    doc,
                    [str(main)],
                    ["cite: pkg/new.txt:9 beyond end of file (5 lines)"],
                ),
                os.path.realpath(str(wt)),
            )
            self.assertIsNone(
                cites.doc_tree(doc, [str(main)], ["## Do has 3 items"])
            )
            self.assertIsNone(
                cites.doc_tree(
                    doc,
                    [str(wt / "pkg")],
                    ["cite: zz.txt not found: cite it with its directory"],
                )
            )

    def test_t6_doc_tree_outside_any_tree(self):
        with temp_dir(prefix="pl-test-bl140b-") as tmp:
            main, _wt = _setup(tmp)
            plain = Path(tmp) / "plain"
            plain.mkdir(parents=True, exist_ok=True)
            probe = subprocess.run(
                ["git", "-C", str(plain), "rev-parse", "--show-toplevel"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if probe.returncode == 0:
                self.skipTest("temp folder lies in a git tree")
            self.assertIsNone(
                cites.doc_tree(
                    str(plain / "brief.md"),
                    [str(main)],
                    ["cite: zz.txt not found: cite it with its directory"],
                )
            )


if __name__ == "__main__":
    unittest.main()
