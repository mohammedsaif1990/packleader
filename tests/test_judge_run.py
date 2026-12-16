"""pl judge run: a judged try with pinned read, try counter, history (B4c)."""

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import jobs
from packleader.agents.template import RunResult
from packleader.judge.run import MAX_TRIES, RUN_PROMPT
from tests.support import temp_dir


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

FAIL_RAW = (
    'note\n{"score": 9, "reason": "bad cite", "defects": '
    '[{"cat": "E", "sev": "blocking", "where": "pkg/a.txt:1", '
    '"problem": "wrong", "fix": "fix it"}]}\n'
)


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


def _wt_names(tmp):
    return [p.name for p in (Path(tmp) / ".packleader" / "judge" / "wt").iterdir()]


def _worktree_lines(tmp):
    proc = subprocess.run(
        ["git", "-C", tmp, "worktree", "list", "--porcelain"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        universal_newlines=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.stdout.splitlines()


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


@needs_git
class RunPassFailTest(unittest.TestCase):
    def test_b4c_t1_pass_then_fail_with_history(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ) as mock_run, mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(argv)
            self.assertEqual(code, 0)
            self.assertIn("GATE: ok", out)
            self.assertIn("judge try 1/3: job j1", out)
            self.assertIn("COMPUTED 10", out)
            self.assertIn("RESULT: ok 10", out)
            self.assertEqual(mock_run.call_args[0][2], "ro")
            self.assertRegex(
                mock_run.call_args[1]["prompt"],
                r"^Follow the judge prompt in \.pl-judge-prompt-[0-9a-f]{12}\.md exactly",
            )
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["try"], 1)
            self.assertEqual(history[0]["result"], "ok")
            self.assertEqual(history[0]["computed"], 10)
            prompt_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "prompt_t1.md"
            )
            self.assertIn(
                "stdlib only", prompt_path.read_text(encoding="utf-8")
            )
            names = _wt_names(tmp)
            self.assertEqual(len(names), 1)
            wt_files = os.listdir(
                str(Path(tmp) / ".packleader" / "judge" / "wt" / names[0])
            )
            self.assertEqual(
                [name for name in wt_files if name.startswith(".pl-judge-prompt")],
                [],
            )
            with open(paths["doc"], "a", encoding="utf-8") as handle:
                handle.write("Extra line of notes.\n")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=FAIL_RAW
            ):
                code, out, _ = _run_cli(argv)
            self.assertEqual(code, 1)
            self.assertIn("RESULT: fail judge 6", out)
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history), 2)


@needs_git
class RunGateFailTest(unittest.TestCase):
    def test_b4c_t2_gate_fail_spends_no_try(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            bad = Path(tmp) / "bad.md"
            bad.write_text("no inventory here\n", encoding="utf-8")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=RunResult("j1", "DONE", 0, 1.0, False),
            ) as mock_run, mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ) as mock_out:
                code, out, _ = _run_cli(
                    ["judge", "run", str(bad),
                     "--source", paths["source"], "--root", tmp]
                )
            self.assertEqual(code, 1)
            self.assertIn("GATE: fail 1 problems", out)
            mock_run.assert_not_called()
            mock_out.assert_not_called()
            self.assertFalse(
                (
                    Path(tmp) / ".packleader" / "judge" / "bad"
                    / "history.json"
                ).exists()
            )


@needs_git
class RunUnchangedTest(unittest.TestCase):
    def test_b4c_t3_same_document_twice_refused(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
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
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, err = _run_cli(argv)
            self.assertEqual(code, 2)
            self.assertIn("unchanged prompt", err)
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history), 1)


@needs_git
class RunTryCounterTest(unittest.TestCase):
    def test_b4c_t4_fourth_try_refused_then_extra(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            state = Path(tmp) / ".packleader" / "judge" / "doc"
            state.mkdir(parents=True, exist_ok=True)
            entries = [
                {
                    "try": i,
                    "at": "2026-01-0%dT00:00:01Z" % i,
                    "member": "app",
                    "ref": "HEAD",
                    "sha": "0" * 40,
                    "prompt_sha1": "p%d" % i,
                    "job": "j1",
                    "model_score": 9,
                    "computed": 10,
                    "result": "ok",
                }
                for i in (1, 2, 3)
            ]
            history_path = state / "history.json"
            history_path.write_text(
                json.dumps(entries, indent=2) + "\n", encoding="utf-8"
            )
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
                code, _, err = _run_cli(argv)
            self.assertEqual(code, 3)
            self.assertIn("3 tries used", err)
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history), 3)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(argv + ["--extra-try"])
            self.assertEqual(code, 0)
            self.assertIn("judge try 4/3", out)
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history), 4)


@needs_git
class RunJobStateTest(unittest.TestCase):
    def test_b4c_t5_job_not_done(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            failed = RunResult("j1", "FAILED", None, 5.0, True)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=failed,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(
                    ["judge", "run", paths["doc"],
                     "--source", paths["source"], "--root", tmp]
                )
            self.assertEqual(code, 1)
            self.assertIn("RESULT: fail job FAILED", out)
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(history[0]["result"], "job FAILED")


@needs_git
class RunUnscorableTest(unittest.TestCase):
    def test_b4c_t6_unscorable_reply(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value="no json"
            ):
                code, out, _ = _run_cli(
                    ["judge", "run", paths["doc"],
                     "--source", paths["source"], "--root", tmp]
                )
            self.assertEqual(code, 1)
            self.assertIn("RESULT: fail unscorable", out)
            raw_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "raw_t1.md"
            )
            self.assertEqual(
                raw_path.read_text(encoding="utf-8"), "no json"
            )
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(history[0]["result"], "unscorable")


@needs_git
class RunMemberTest(unittest.TestCase):
    def test_b4c_t7_member_selection_errors(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp, two_members=True)
            code, _, err = _run_cli(
                ["judge", "run", paths["doc"],
                 "--source", paths["source"], "--root", tmp]
            )
            self.assertEqual(code, 2)
            self.assertIn("--member is required (members: app, srv)", err)
            code, _, err = _run_cli(
                ["judge", "run", paths["doc"],
                 "--source", paths["source"], "--root", tmp,
                 "--member", "zz"]
            )
            self.assertEqual(code, 2)
            self.assertIn("unknown member zz", err)


@needs_git
class RunWorktreeTest(unittest.TestCase):
    def test_b4c_t8_worktree_reuse_and_mismatch(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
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
            with open(paths["doc"], "a", encoding="utf-8") as handle:
                handle.write("Extra line of notes.\n")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, _ = _run_cli(argv)
            self.assertEqual(code, 0)
            names = _wt_names(tmp)
            self.assertEqual(len(names), 1)
            listed = [
                line
                for line in _worktree_lines(tmp)
                if line.startswith("worktree ") and names[0] in line
            ]
            self.assertEqual(len(listed), 1)
            wt_dir = Path(tmp) / ".packleader" / "judge" / "wt" / names[0]
            _git("worktree", "remove", "--force", str(wt_dir), cwd=tmp)
            wt_dir.mkdir(parents=True, exist_ok=True)
            (wt_dir / "stray.txt").write_text("not a worktree\n",
                                              encoding="utf-8")
            with open(paths["doc"], "a", encoding="utf-8") as handle:
                handle.write("More notes.\n")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, err = _run_cli(argv)
            self.assertEqual(code, 2)
            self.assertIn("is not at", err)


class RunConfigTest(unittest.TestCase):
    def test_b4c_t9_judge_table(self):
        from packleader import config

        def minimal():
            return {
                "version": "0.0.1",
                "schema": 1,
                "product": "acme",
                "members": {"api": {"role": "api", "base": "main"}},
            }

        data = minimal()
        data["judge"] = 3
        errors, _ = config.validate(data)
        self.assertIn("judge: expected table, got int", errors)
        data = minimal()
        data["judge"] = {"rules": [""]}
        errors, _ = config.validate(data)
        self.assertIn("judge.rules: empty path", errors)
        data = minimal()
        data["judge"] = {"rules": "x"}
        errors, _ = config.validate(data)
        self.assertIn("judge.rules: expected list of strings", errors)
        data = minimal()
        data["judge"] = {"other": 1}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertIn("unknown key 'judge.other' ignored", warnings)
        data = minimal()
        data["judge"] = {"rules": ["rules.md"]}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_bl53_t1_config_gate_modules(self):
        from packleader import config

        def minimal():
            return {
                "version": "0.0.1",
                "schema": 1,
                "product": "acme",
                "members": {"api": {"role": "api", "base": "main"}},
            }

        data = minimal()
        data["judge"] = {"gate_modules": ["r.py"]}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        data = minimal()
        data["judge"] = {"gate_modules": "r.py"}
        errors, _ = config.validate(data)
        self.assertIn(
            "judge.gate_modules: expected list of strings", errors
        )
        data = minimal()
        data["judge"] = {"gate_modules": [""]}
        errors, _ = config.validate(data)
        self.assertIn("judge.gate_modules: empty path", errors)
        data = minimal()
        data["judge"] = {"gate_modules": [3]}
        errors, _ = config.validate(data)
        self.assertIn(
            "judge.gate_modules: expected list of strings", errors
        )


@needs_git
class RunOutputErrorTest(unittest.TestCase):
    def test_b4c_t10_output_error(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output",
                side_effect=jobs.JobError("gone"),
            ):
                code, out, _ = _run_cli(
                    ["judge", "run", paths["doc"],
                     "--source", paths["source"], "--root", tmp]
                )
            self.assertEqual(code, 1)
            self.assertIn(
                "RESULT: fail unscorable (output: gone)", out
            )
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["result"], "unscorable")
            self.assertEqual(history[0]["job"], "j1")
            self.assertIsNone(history[0]["model_score"])
            self.assertIsNone(history[0]["computed"])
            raw_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "raw_t1.md"
            )
            self.assertFalse(raw_path.exists())


class TempDirReadOnlyTest(unittest.TestCase):
    def test_b4c_t11_temp_dir_removes_read_only(self):
        with temp_dir(prefix="pl-test-temp-dir-") as tmp:
            target = os.path.join(tmp, "ro.txt")
            Path(target).write_text("read-only\n", encoding="utf-8")
            os.chmod(target, stat.S_IREAD)
            self.assertTrue(os.path.exists(target))
        self.assertFalse(os.path.exists(tmp))


class RunConstantsTest(unittest.TestCase):
    def test_b4c_t10_module_constants(self):
        self.assertEqual(MAX_TRIES, 3)
        self.assertEqual(
            RUN_PROMPT,
            "Follow the judge prompt in %s exactly "
            "(read it first). You are read-only. End with only the JSON line.",
        )


@needs_git
class RunGateModulesTest(unittest.TestCase):
    def test_bl53_t5_judge_run_reports_module_problem(self):
        with temp_dir(prefix="pl-test-judge-run-") as tmp:
            paths = _write_repo(tmp)
            (Path(tmp) / "rule_x.py").write_text(
                "def check(doc, roots):\n"
                '    return ["needs a rollback note"]\n',
                encoding="utf-8",
            )
            product_path = Path(tmp) / ".packleader" / "product.toml"
            text = product_path.read_text(encoding="utf-8")
            text = text.replace(
                'rules = ["rules.md"]',
                'rules = ["rules.md"]\ngate_modules = ["rule_x.py"]',
            )
            product_path.write_text(text, encoding="utf-8")
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=RunResult("j1", "DONE", 0, 1.0, False),
            ) as mock_run, mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(
                    ["judge", "run", paths["doc"],
                     "--source", paths["source"], "--root", tmp]
                )
            self.assertEqual(code, 1)
            self.assertIn(
                "- rule rule_x.py: needs a rollback note", out
            )
            self.assertIn("GATE: fail 1 problems", out)
            mock_run.assert_not_called()
            self.assertFalse(
                (
                    Path(tmp) / ".packleader" / "judge" / "doc"
                    / "history.json"
                ).exists()
            )


if __name__ == "__main__":
    unittest.main()
