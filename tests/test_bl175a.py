"""Worktree cites read before the base (BL-175a)."""

import os
import subprocess
import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_judge_run import _git, _run_cli, needs_git

SHORT = "one\ntwo\n"
LONG = "one\ntwo\nthree\nfour\nfive\n"


def _repo(folder, text):
    pkg = os.path.join(folder, "pkg")
    os.makedirs(pkg, exist_ok=True)
    with open(os.path.join(pkg, "mod.py"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    _git("init", "-q", cwd=folder)
    _git("add", ".", cwd=folder)
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "init",
        cwd=folder,
    )
    return folder


class ReadOrderTest(unittest.TestCase):
    @needs_git
    def test_worktree_of_the_same_repository_is_read_first(self):
        with temp_dir(prefix="pl-test-bl175a-") as outer:
            base = os.path.join(outer, "base")
            os.makedirs(base)
            _repo(base, SHORT)
            tree = os.path.join(outer, "tree")
            subprocess.run(
                ["git", "-C", base, "worktree", "add", "-q", "--detach", tree],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            Path(tree, "pkg", "mod.py").write_text(LONG, encoding="utf-8")
            for cite in ("pkg/mod.py:5", "mod.py:5"):
                problems, report = cites.scan(cite, [base, tree], [tree])
                self.assertEqual(problems, [])
                self.assertIn("five", report)

    @needs_git
    def test_other_folders_are_read_after_the_base(self):
        with temp_dir(prefix="pl-test-bl175a-") as outer:
            base = os.path.join(outer, "base")
            os.makedirs(base)
            _repo(base, SHORT)
            cite = "pkg/mod.py:5"
            other = os.path.join(outer, "other")
            os.makedirs(other)
            _repo(other, LONG)
            problems, _ = cites.scan(cite, [base, other], [other])
            self.assertEqual(len(problems), 1)
            self.assertIn("beyond end of file", problems[0])
            plain = os.path.join(outer, "plain")
            os.makedirs(os.path.join(plain, "pkg"))
            Path(plain, "pkg", "mod.py").write_text(LONG, encoding="utf-8")
            problems, _ = cites.scan(cite, [base, plain], [plain])
            self.assertEqual(len(problems), 1)
            self.assertIn("beyond end of file", problems[0])


class MissingFileTest(unittest.TestCase):
    def test_message_fits_the_cite(self):
        with temp_dir(prefix="pl-test-bl175a-") as tmp:
            problems, _ = cites.scan("pkg/gone.py:1\ngone.py:1\n", [tmp])
            self.assertEqual(
                problems,
                [
                    "pkg/gone.py not found: no file with this path in the folders read",
                    "gone.py not found: cite it with its directory",
                ],
            )
            hint = cites.member_hint([problems[0]], ["a", "b"])
            self.assertIn("--cite-root", hint)

    @needs_git
    def test_gate_names_the_tree_of_the_brief(self):
        with temp_dir(prefix="pl-test-bl175a-") as outer:
            home = os.path.join(outer, "home")
            os.makedirs(home)
            _repo(home, SHORT)
            doc = os.path.join(home, "brief.md")
            Path(doc).write_text("pkg/gone.py:1\n", encoding="utf-8")
            elsewhere = os.path.join(outer, "elsewhere")
            os.makedirs(elsewhere)
            problems, _ = cites.scan("pkg/gone.py:1\n", [elsewhere])
            self.assertEqual(len(problems), 1)
            self.assertEqual(
                os.path.realpath(cites.doc_tree(doc, [elsewhere], problems)),
                os.path.realpath(home),
            )


class CitesCommandTest(unittest.TestCase):
    def test_cites_command_names_the_folders_read(self):
        with temp_dir(prefix="pl-test-bl175a-") as tmp:
            os.makedirs(os.path.join(tmp, "pkg"))
            Path(tmp, "pkg", "mod.py").write_text("one\ntwo\n", encoding="utf-8")
            bad = os.path.join(tmp, "bad.md")
            Path(bad).write_text("pkg/gone.py:1\n", encoding="utf-8")
            code, out, _ = _run_cli(["judge", "cites", bad, "--root", tmp])
            self.assertEqual(code, 1)
            self.assertIn("cites read from: " + os.path.realpath(tmp), out)
            good = os.path.join(tmp, "good.md")
            Path(good).write_text("pkg/mod.py:1\n", encoding="utf-8")
            code, out, _ = _run_cli(["judge", "cites", good, "--root", tmp])
            self.assertEqual(code, 0)
            self.assertNotIn("cites read from:", out)


if __name__ == "__main__":
    unittest.main()
