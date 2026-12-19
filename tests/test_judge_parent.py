"""Parent plan as fixed judge context (`pl judge run --parent`, BL-54b)."""

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import plan
from packleader.agents.template import RunResult
from packleader.judge import prompt
from tests.support import temp_dir


GOAL = "Ship the widget export."
CONSTRAINTS = "- stdlib only\n- no schema change"
PARENT_V1 = "# Parent\n\n## Goal\n" + GOAL + "\n\n## Constraints\n" + CONSTRAINTS + "\n\n## Sections\n- S1: Core\n"
NO_GOAL = "# Parent\n\n## Constraints\n- stdlib only\n"
SPLIT_PARENT_V1 = "# Parent\n\n## Sections\n- S1: Core\n"
CHILD = "Parent: parent.md\nCovers: S1\n\nbody\n"


def _clean_doc():
    """Copy of the clean document the B4b tests build."""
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


PASS_RAW = 'note\n{"score": 9, "reason": "clean", "defects": []}\n'


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _git(*args, cwd):
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _write_repo(tmp, two_members=False):
    root = Path(tmp)
    pack = root / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[members.app]",
        'role = "api"',
        'base = "main"',
        "",
    ]
    if two_members:
        lines += ['[members.srv]', 'role = "api"', 'base = "main"', ""]
    lines += ["[judge]", 'rules = ["rules.md"]', ""]
    (pack / "product.toml").write_text("\n".join(lines), encoding="utf-8")
    (root / "rules.md").write_text("stdlib only\n", encoding="utf-8")
    doc = root / "doc.md"
    doc.write_text(_clean_doc(), encoding="utf-8")
    source = root / "source.md"
    source.write_text("the source asks for one item\n", encoding="utf-8")
    _git("init", cwd=tmp)
    _git("add", ".", cwd=tmp)
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "init",
        cwd=tmp,
    )
    return {"doc": str(doc), "source": str(source), "root": tmp}


def _write(dirpath, name, text):
    path = Path(dirpath) / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


def _run_split(parent, children, root):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = plan.split_check(parent, children, root=root)
    return code, out.getvalue(), err.getvalue()


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


class ParentBlockTest(unittest.TestCase):
    def test_bl54b_t1_prompt_fixed_context(self):
        text = prompt.build(
            "doc",
            "src",
            "/r",
            "b",
            "abc",
            rules="",
            parent_block=prompt.parent_block(GOAL, CONSTRAINTS),
        )
        self.assertIn(
            "## Fixed context: parent plan (not re-judged)", text
        )
        self.assertIn(GOAL, text)
        self.assertIn("- no schema change", text)
        self.assertLess(
            text.index("## Fixed context: parent plan (not re-judged)"),
            text.index("## The document being scored"),
        )
        self.assertIn(
            "Parent constraints (fixed):\nnone stated\n",
            prompt.parent_block(GOAL, ""),
        )


class ParentContextTest(unittest.TestCase):
    def test_bl54b_t2_parent_context(self):
        self.assertEqual(
            plan.parent_context(PARENT_V1), (GOAL, CONSTRAINTS)
        )
        self.assertIsNone(plan.parent_context(NO_GOAL))
        self.assertIsNone(
            plan.parent_context("# P\n\n## Goal\n\n## Sections\n- S1: x\n")
        )


@needs_git
class RunRecordsParentHashTest(unittest.TestCase):
    def test_bl54b_t3_run_records_parent_hash(self):
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            paths = _write_repo(tmp)
            parent = str(Path(tmp) / "parent.md")
            Path(parent).write_text(PARENT_V1, encoding="utf-8", newline="\n")
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
                "--parent", parent,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(argv)
            self.assertEqual(code, 0)
            self.assertIn("GATE: ok", out)
            self.assertIn("RESULT: ok", out)
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc"
                / "history.json"
            )
            history = json.loads(
                history_path.read_text(encoding="utf-8")
            )
            self.assertEqual(
                history[-1]["parent_sha256"],
                hashlib.sha256(PARENT_V1.encode("utf-8")).hexdigest(),
            )
            prompt_text = (
                Path(tmp) / ".packleader" / "judge" / "doc"
                / "prompt_t1.md"
            ).read_text(encoding="utf-8")
            self.assertIn(GOAL, prompt_text)
            self.assertIn(
                "## Fixed context: parent plan (not re-judged)",
                prompt_text,
            )


@needs_git
class RunMissingParentTest(unittest.TestCase):
    def test_bl54b_t4_run_missing_parent(self):
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            paths = _write_repo(tmp)
            missing = str(Path(tmp) / "missing.md")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=RunResult("j1", "DONE", 0, 1.0, False),
            ) as mock_run, mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, err = _run_cli(
                    ["judge", "run", paths["doc"],
                     "--source", paths["source"], "--root", tmp,
                     "--parent", missing]
                )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertEqual(
                err,
                "packleader: error: cannot read %s: FileNotFoundError\n"
                % missing,
            )
            mock_run.assert_not_called()
            self.assertFalse(
                (Path(tmp) / ".packleader" / "judge" / "wt").exists()
            )


@needs_git
class RunParentWithoutGoalTest(unittest.TestCase):
    def test_bl54b_t5_run_parent_without_goal(self):
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            paths = _write_repo(tmp)
            parent = str(Path(tmp) / "parent.md")
            Path(parent).write_text(NO_GOAL, encoding="utf-8")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=RunResult("j1", "DONE", 0, 1.0, False),
            ) as mock_run, mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, err = _run_cli(
                    ["judge", "run", paths["doc"],
                     "--source", paths["source"], "--root", tmp,
                     "--parent", parent]
                )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertEqual(
                err,
                "packleader: error: %s: no ## Goal section\n" % parent,
            )
            mock_run.assert_not_called()


class SplitCheckStaleTest(unittest.TestCase):
    def _write_state(self, tmp, recorded_sha):
        parent = _write(tmp, "parent.md", SPLIT_PARENT_V1)
        c1 = _write(tmp, "c1.md", CHILD)
        state = Path(tmp) / ".packleader" / "judge" / "c1"
        state.mkdir(parents=True, exist_ok=True)
        (state / "history.json").write_text(
            json.dumps(
                [
                    {
                        "try": 1,
                        "result": "ok",
                        "parent_sha256": recorded_sha,
                    }
                ],
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return parent, c1

    def test_bl54b_t6_split_check_stale_child(self):
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            recorded = hashlib.sha256(
                SPLIT_PARENT_V1.encode("utf-8")
            ).hexdigest()
            parent, c1 = self._write_state(tmp, recorded)
            Path(parent).write_text(
                SPLIT_PARENT_V1 + "\n## Notes\nedited\n",
                encoding="utf-8",
            )
            code, out, _ = _run_split(parent, [c1], tmp)
            self.assertEqual(code, 1)
            self.assertEqual(
                out,
                "STALE: c1.md\nCOVERAGE: 1/1 sections (100%)\n"
                "SPLIT: fail 1 problems\n",
            )

    def test_bl54b_t7_split_check_fresh_child(self):
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            recorded = hashlib.sha256(
                SPLIT_PARENT_V1.encode("utf-8")
            ).hexdigest()
            parent, c1 = self._write_state(tmp, recorded)
            code, out, _ = _run_split(parent, [c1], tmp)
            self.assertEqual(code, 0)
            self.assertEqual(
                out, "COVERAGE: 1/1 sections (100%)\nSPLIT: ok\n"
            )

    def test_bl54b_t8_split_check_bad_history(self):
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            parent = _write(tmp, "parent.md", SPLIT_PARENT_V1)
            c1 = _write(tmp, "c1.md", CHILD)
            state = Path(tmp) / ".packleader" / "judge" / "c1"
            state.mkdir(parents=True, exist_ok=True)
            (state / "history.json").write_text(
                "not json", encoding="utf-8"
            )
            code, out, _ = _run_split(parent, [c1], tmp)
            self.assertEqual(code, 1)
            self.assertEqual(
                out,
                "- c1.md: bad judge history\n"
                "COVERAGE: 1/1 sections (100%)\n"
                "SPLIT: fail 1 problems\n",
            )


@needs_git
class NoParentUnchangedTest(unittest.TestCase):
    def test_bl54b_t9_no_parent_unchanged(self):
        text = prompt.build(
            "## Doc\nalpha",
            "the source asks for one item",
            "/repo",
            "main",
            "abc123",
            rules="stdlib only",
        )
        self.assertEqual(
            hashlib.sha1(text.encode("utf-8")).hexdigest(),
            "8dc8830f28cb3523f66ea95b8b50f14e853a5cde",
        )
        with temp_dir(prefix="pl-test-judge-parent-") as tmp:
            paths = _write_repo(tmp)
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, _ = _run_cli(argv)
            self.assertEqual(code, 0)
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc"
                / "history.json"
            )
            history = json.loads(
                history_path.read_text(encoding="utf-8")
            )
            self.assertEqual(
                set(history[-1].keys()),
                {
                    "try",
                    "at",
                    "member",
                    "ref",
                    "sha",
                    "prompt_sha1",
                    "job",
                    "model_score",
                    "computed",
                    "result",
                    "doc_sha1",
                    "doc_tree",
                    "doc_tree_head",
                },
            )
            prompt_text = (
                Path(tmp) / ".packleader" / "judge" / "doc"
                / "prompt_t1.md"
            ).read_text(encoding="utf-8")
            self.assertNotIn("Fixed context", prompt_text)


if __name__ == "__main__":
    unittest.main()
