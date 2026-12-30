"""Pre-judge gate and cite checks (BL-10 / B4b, round 1)."""

import contextlib
import io
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from packleader import cli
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


def _without_heading(doc, name):
    lines = doc.splitlines()
    out = []
    skip = False
    for line in lines:
        if line.startswith("### "):
            skip = line[len("### "):] == name
            if skip:
                continue
        if not skip:
            out.append(line)
    return "\n".join(out) + "\n"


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


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _write_repo(root):
    pkg_b = Path(root) / "pkg" / "b"
    pkg_b.mkdir(parents=True, exist_ok=True)
    (Path(root) / "other").mkdir(parents=True, exist_ok=True)
    (Path(root) / "pkg" / "a.txt").write_text(
        "one\ntwo\nthree\nfour\nfive\n", encoding="utf-8"
    )
    (Path(root) / "pkg" / "b" / "c.txt").write_text(
        "left\n", encoding="utf-8"
    )
    (Path(root) / "other" / "c.txt").write_text(
        "right\n", encoding="utf-8"
    )


CITED_DOC = "pkg/a.txt:2-3\n:4\nc.txt:1\nzz.txt:1\npkg/a.txt:9\n"


class GateCleanTest(unittest.TestCase):
    def test_b4b_t1_clean_passes_built_and_plain(self):
        doc = _clean_doc()
        self.assertEqual(gate.check(doc, ["."]), [])
        built = "Demo header\n## The document being scored\n" + doc
        self.assertEqual(gate.check(gate.document(built), ["."]), [])


class GateInventoryTest(unittest.TestCase):
    def test_b4b_t2_inventory_shapes(self):
        doc = (
            "## Tests\n"
            "- T1 asserts `x` works. Red on base: yes. (Do 1)\n"
            "## Do\n"
            "1. do it\n"
        )
        problems = gate.check(doc, ["."])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith('no "## Inventory"'))
        missing = gate.check(_without_heading(_clean_doc(), "Harness"), ["."])
        self.assertIn("Inventory lacks ### Harness", missing)
        empty = _replace_body(_clean_doc(), "Edges", ["|---|"])
        self.assertIn(
            "Inventory ### Edges is empty", gate.check(empty, ["."])
        )
        nogrep = _replace_body(
            _clean_doc(),
            "Functions changed",
            ["| `alpha` | touched today |"],
        )
        self.assertIn(
            "Inventory ### Functions changed shows no grep or count: "
            "callers must come from a grep, for example "
            '- `f`: `grep -rn "f(" src`: 3 hits, the definition and 2 calls',
            gate.check(nogrep, ["."]),
        )


class GateTestsTest(unittest.TestCase):
    def test_b4b_t3_test_bullets(self):
        doc = _clean_doc().replace("## Do", "- T2 checks it\n## Do")
        found = [p for p in gate.check(doc, ["."]) if p.startswith("test T2")]
        self.assertEqual(
            found,
            [
                "test T2 asserts no exact backticked literal",
                'test T2 has no "Red on base:" clause (a test that passes on base on purpose '
                'says "Regression guard (passes on base)" instead)',
            ],
        )
        good = _clean_doc().replace(
            "## Do",
            "- T3 checks `z`, regression guard (passes on base)\n## Do",
        )
        self.assertEqual(gate.check(good, ["."]), [])
        good_the = _clean_doc().replace(
            "## Do",
            "- T3 checks `z`, regression guard (passes on the base)\n## Do",
        )
        self.assertEqual(gate.check(good_the, ["."]), [])


class GatePointerTest(unittest.TestCase):
    def test_b4b_t4_pointer_line(self):
        phrase = "uses the same " + "rule as foo"
        doc = "\n".join(
            [
                "# Demo plan",
                "## Inventory",
                "### Functions changed",
                "| `alpha` | grep count 2 |",
                "beta " + phrase + " for errors",
                "### Siblings",
                "| beta | left |",
                "### Registration",
                "gamma is listed under the demo panel.",
                "### Edges",
                "| delta | covered |",
                "### Harness",
                "| T1 | temp dir helper |",
                "### State readers",
                "none stored.",
                "### Tests pinning today",
                "none.",
                "## Tests",
                "- T1 asserts `alpha` works. Red on base: yes. (Do 1)",
                "## Do",
                "1. do it",
                "",
            ]
        )
        problems = gate.check(doc, ["."])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith('line 5: "'))


class GateDoTest(unittest.TestCase):
    def test_b4b_t5_do_coverage(self):
        doc = _clean_doc() + "2. run it\n"
        self.assertIn(
            'Do 2 has no test: name it "(Do 2)" in a test bullet, '
            'or add "No test: Do 2 because ..."',
            gate.check(doc, ["."]),
        )
        noted = doc + "No test: Do 2 because it is docs\n"
        self.assertEqual(gate.check(noted, ["."]), [])


class GateAlsoTest(unittest.TestCase):
    def test_b4b_t6_also_and_open_wording(self):
        word = "TB" + "D"
        doc = (
            _clean_doc()
            + "## Also\n"
            + "Move this item into place.\n"
            + "A note marked " + word + " for later.\n"
        )
        problems = gate.check(doc, ["."])
        self.assertIn(
            '"## Also" section: rewrite the item in place', problems
        )
        num = doc.splitlines().index("A note marked " + word + " for later.") + 1
        self.assertIn(
            'line %d: open question "%s" (TB-D / find out / if none-style wording): settle it before judging'
            % (num, word),
            problems,
        )
        self.assertEqual(len(problems), 2)
        def has_open(problems): return any("open question" in p for p in problems)
        # Red on base: round-1 pattern `if none\b,?` reported
        # `if none-style wording`; the D2.7 pattern `if none,? ` does not.
        hyphen = _clean_doc() + "A note on if none-style wording here.\n"
        self.assertFalse(has_open(gate.check(hyphen, ["."])))
        period = _clean_doc() + "A note: if none.\n"
        self.assertFalse(has_open(gate.check(period, ["."])))
        comma = _clean_doc() + "A note: if none, skip for now.\n"
        self.assertTrue(has_open(gate.check(comma, ["."])))
        space = _clean_doc() + "A note: if none skip for now.\n"
        self.assertTrue(has_open(gate.check(space, ["."])))


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class CitesGitTest(unittest.TestCase):
    def test_b4b_t7_cites_in_git_repo(self):
        with temp_dir(prefix="pl-test-gate-") as tmp:
            subprocess.run(
                ["git", "init"],
                cwd=tmp,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _write_repo(tmp)
            subprocess.run(
                ["git", "add", "."],
                cwd=tmp,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            problems, report = cites.scan(CITED_DOC, [tmp])
        self.assertIn("--- pkg/a.txt:2-3", report)
        self.assertIn("   2: ", report)
        self.assertIn("   3: ", report)
        self.assertIn("--- pkg/a.txt:4", report)
        self.assertIn(
            "c.txt is ambiguous: found as other/c.txt, pkg/b/c.txt; cite it with its directory",
            problems,
        )
        self.assertIn(
            "zz.txt not found: cite it with its directory",
            problems,
        )
        self.assertIn(
            "pkg/a.txt:9 beyond end of file (5 lines)", problems
        )
        self.assertEqual(len(problems), 3)


class CitesWalkTest(unittest.TestCase):
    def test_b4b_t8_cites_without_git(self):
        with temp_dir(prefix="pl-test-gate-") as tmp:
            _write_repo(tmp)
            problems, report = cites.scan(CITED_DOC, [tmp])
        self.assertIn("--- pkg/a.txt:2-3", report)
        self.assertIn(
            "c.txt is ambiguous: found as other/c.txt, pkg/b/c.txt; cite it with its directory",
            problems,
        )
        self.assertIn(
            "zz.txt not found: cite it with its directory",
            problems,
        )
        self.assertIn(
            "pkg/a.txt:9 beyond end of file (5 lines)", problems
        )
        self.assertEqual(len(problems), 3)


class GateCliTest(unittest.TestCase):
    def test_b4b_t9_cli_exits(self):
        with temp_dir(prefix="pl-test-gate-") as tmp:
            clean = Path(tmp) / "doc.md"
            clean.write_text(_clean_doc(), encoding="utf-8")
            code, out, _ = _run_cli(
                ["judge", "gate", str(clean), "--root", tmp]
            )
            self.assertEqual(code, 0)
            self.assertIn("GATE: ok", out)
            failing = Path(tmp) / "bad.md"
            failing.write_text(
                _clean_doc() + "## Also\nExtra note.\n", encoding="utf-8"
            )
            code, out, _ = _run_cli(
                ["judge", "gate", str(failing), "--root", tmp]
            )
            self.assertEqual(code, 1)
            self.assertIn("GATE: fail 1 problems", out)
            self.assertEqual(
                sum(
                    1
                    for line in out.splitlines()
                    if line.startswith("- ")
                ),
                1,
            )
            code, _, err = _run_cli(
                ["judge", "gate", str(Path(tmp) / "missing.md")]
            )
            self.assertEqual(code, 2)
            self.assertIn("packleader: error:", err)
            sample = Path(tmp) / "sample.txt"
            sample.write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
            refs = Path(tmp) / "refs.md"
            refs.write_text("sample.txt:2\n", encoding="utf-8")
            code, _, _ = _run_cli(
                ["judge", "cites", str(refs), "--root", tmp]
            )
            self.assertEqual(code, 0)
            dead = Path(tmp) / "dead.md"
            dead.write_text("sample.txt:9\n", encoding="utf-8")
            code, out, _ = _run_cli(
                ["judge", "cites", str(dead), "--root", tmp]
            )
            self.assertEqual(code, 1)
            self.assertIn("!! ", out)


class GateModulesTest(unittest.TestCase):
    def test_bl53_t2_module_runs_and_prefixes(self):
        with temp_dir(prefix="pl-test-gate-modules-") as tmp:
            (Path(tmp) / "my_rule.py").write_text(
                "def check(doc, roots):\n"
                '    return ["len=%d first=%s roots=%s"'
                ' % (len(doc), doc.splitlines()[0], roots)]\n',
                encoding="utf-8",
            )
            (Path(tmp) / "ok_rule.py").write_text(
                "def check(doc, roots):\n"
                "    return []\n",
                encoding="utf-8",
            )
            found = gate.run_modules(
                "a b\nc\n", ["R"], ["my_rule.py", "ok_rule.py"], tmp
            )
            self.assertEqual(
                found, ["rule my_rule.py: len=6 first=a b roots=['R']"]
            )
            abs_found = gate.run_modules(
                "a b\nc\n", ["R"], [str(Path(tmp) / "my_rule.py")], tmp
            )
            self.assertEqual(
                abs_found, ["rule my_rule.py: len=6 first=a b roots=['R']"]
            )
            self.assertEqual(gate.run_modules("x", [], [], tmp), [])

    def test_bl53_t3_broken_modules_are_problems(self):
        with temp_dir(prefix="pl-test-gate-modules-") as tmp:
            (Path(tmp) / "syntax.py").write_text(
                "def check(\n", encoding="utf-8"
            )
            (Path(tmp) / "boom_load.py").write_text(
                'raise ValueError("bad  load")\n', encoding="utf-8"
            )
            (Path(tmp) / "nocheck.py").write_text(
                "x = 1\n", encoding="utf-8"
            )
            (Path(tmp) / "boom_run.py").write_text(
                "def check(doc, roots):\n"
                '    raise KeyError("k")\n',
                encoding="utf-8",
            )
            (Path(tmp) / "wrong_type.py").write_text(
                'def check(doc, roots):\n'
                '    return "oops"\n',
                encoding="utf-8",
            )
            found = gate.run_modules(
                "d",
                [],
                [
                    "syntax.py",
                    "boom_load.py",
                    "nocheck.py",
                    "boom_run.py",
                    "wrong_type.py",
                    "missing.py",
                ],
                tmp,
            )
            self.assertEqual(len(found), 6)
            self.assertTrue(
                found[0].startswith("rule syntax.py: cannot load (SyntaxError: ")
            )
            self.assertEqual(
                found[1],
                "rule boom_load.py: cannot load (ValueError: bad load)",
            )
            self.assertEqual(
                found[2], "rule nocheck.py: no check(doc, roots) function"
            )
            self.assertEqual(
                found[3], "rule boom_run.py: check raised KeyError: 'k'"
            )
            self.assertEqual(
                found[4],
                "rule wrong_type.py: check must return a list of strings",
            )
            self.assertTrue(
                found[5].startswith(
                    "rule missing.py: cannot load (FileNotFoundError: "
                )
            )

    def test_bl53_t4_no_bytecode_in_the_pack(self):
        with temp_dir(prefix="pl-test-gate-modules-") as tmp:
            (Path(tmp) / "my_rule.py").write_text(
                "def check(doc, roots):\n"
                "    return []\n",
                encoding="utf-8",
            )
            saved = sys.dont_write_bytecode
            try:
                sys.dont_write_bytecode = False
                gate.run_modules("d", [], ["my_rule.py"], tmp)
                self.assertFalse((Path(tmp) / "__pycache__").exists())
                self.assertFalse(sys.dont_write_bytecode)
                sys.dont_write_bytecode = True
                gate.run_modules("d", [], ["my_rule.py"], tmp)
                self.assertFalse((Path(tmp) / "__pycache__").exists())
                self.assertTrue(sys.dont_write_bytecode)
            finally:
                sys.dont_write_bytecode = saved


if __name__ == "__main__":
    unittest.main()
