"""BL-175b: the gate checks at a ref, and gate and judge read a worktree as it is on disk."""

import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import fingerprint
from packleader.agents.template import RunResult
from packleader.judge import cites as _cites
from packleader.judge import history
from tests.support import temp_dir
from tests.test_judge_run import PASS_RAW, _git, _run_cli, _write_repo, needs_git


def _out(*args, cwd):
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        encoding="utf-8",
        errors="replace",
    )
    return (proc.stdout or "").strip()


def _commit(folder):
    _git("add", ".", cwd=folder)
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "x",
        cwd=folder,
    )


def _tree(tmp):
    base = os.path.join(tmp, "base")
    os.makedirs(base, exist_ok=True)
    paths = _write_repo(base)
    tree = os.path.join(tmp, "tree")
    _git("worktree", "add", "-q", "--detach", tree, cwd=base)
    Path(tree, "new.txt").write_text("one\ntwo\n", encoding="utf-8")
    doc = Path(paths["doc"])
    doc.write_text("See new.txt:2.\n" + doc.read_text(encoding="utf-8"), encoding="utf-8")
    return base, tree, paths


@needs_git
class SnapshotTest(unittest.TestCase):
    def test_snapshot_holds_the_files_on_disk(self):
        with temp_dir(prefix="pl-test-bl175b-") as tmp:
            base, tree, paths = _tree(tmp)
            before = _out("status", "--porcelain", cwd=tree)
            sha, err = fingerprint.snapshot(tree)
            self.assertIsNotNone(sha)
            self.assertEqual(err, "")
            self.assertEqual(
                _out("show", sha + ":new.txt", cwd=base).splitlines(),
                ["one", "two"],
            )
            self.assertEqual(
                _out("rev-parse", sha + "^", cwd=base),
                _out("rev-parse", "HEAD", cwd=base),
            )
            again, _ = fingerprint.snapshot(tree)
            self.assertEqual(again, sha)
            sub, _ = fingerprint.snapshot(os.path.join(tree, ".packleader"))
            self.assertEqual(sub, sha)
            self.assertEqual(_out("status", "--porcelain", cwd=tree), before)
            Path(tree, "new.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
            changed, _ = fingerprint.snapshot(tree)
            self.assertNotEqual(changed, sha)

    def test_snapshot_outside_git_gives_the_message(self):
        with temp_dir(prefix="pl-test-bl175b-") as tmp:
            plain = os.path.join(tmp, "plain")
            os.mkdir(plain)
            sha, message = fingerprint.snapshot(plain)
            self.assertIsNone(sha)
            self.assertTrue(message)


@needs_git
class GateAtTest(unittest.TestCase):
    def test_gate_reads_the_ref(self):
        with temp_dir(prefix="pl-test-bl175b-") as tmp:
            base, tree, paths = _tree(tmp)
            _commit(tree)
            ref = _out("rev-parse", "HEAD", cwd=tree)
            code, out, err = _run_cli(
                ["judge", "gate", paths["doc"], "--root", base, "--ref", ref]
            )
            self.assertEqual(code, 0)
            self.assertIn("checking member app in", out)
            self.assertTrue(out.strip().endswith("GATE: ok"))
            code, out, err = _run_cli(
                ["judge", "gate", paths["doc"], "--root", base, "--ref", "HEAD"]
            )
            self.assertEqual(code, 1)
            self.assertIn("cite: new.txt not found", out)
            self.assertIn(_cites.MISSING_NAME, out)

    def test_gate_reads_the_worktree_on_disk(self):
        with temp_dir(prefix="pl-test-bl175b-") as tmp:
            base, tree, paths = _tree(tmp)
            with mock.patch(
                "packleader.agents.template.run_and_wait"
            ) as mock_run:
                code, out, err = _run_cli(
                    ["judge", "gate", paths["doc"], "--root", base, "--worktree", tree]
                )
            self.assertEqual(code, 0)
            self.assertTrue(out.strip().endswith("GATE: ok"))
            mock_run.assert_not_called()
            self.assertFalse(history.history_file(base, paths["doc"]).exists())

    def test_refused_folders(self):
        with temp_dir(prefix="pl-test-bl175b-") as tmp:
            base, tree, paths = _tree(tmp)
            other = os.path.join(tmp, "other")
            _write_repo(other)
            code, out, err = _run_cli(
                ["judge", "gate", paths["doc"], "--root", base, "--worktree", other]
            )
            self.assertEqual(code, 2)
            self.assertIn("not a worktree of the repository in", err)
            missing = os.path.join(tmp, "missing")
            code, out, err = _run_cli(
                ["judge", "gate", paths["doc"], "--root", base, "--worktree", missing]
            )
            self.assertEqual(code, 2)
            self.assertIn("not a directory", err)
            code, out, err = _run_cli(
                [
                    "judge",
                    "gate",
                    paths["doc"],
                    "--root",
                    base,
                    "--root",
                    other,
                    "--worktree",
                    tree,
                ]
            )
            self.assertEqual(code, 2)
            self.assertIn("take one --root", err)


@needs_git
class RunAtTest(unittest.TestCase):
    def test_run_judges_the_worktree_on_disk(self):
        with temp_dir(prefix="pl-test-bl175b-") as tmp:
            base, tree, paths = _tree(tmp)
            seen = []

            def fake_run(*args, **kwargs):
                text = Path(kwargs["workdir"], "new.txt").read_text(encoding="utf-8")
                seen.append(text)
                return RunResult("j1", "DONE", 0, 1.0, False)

            with mock.patch(
                "packleader.agents.template.run_and_wait", side_effect=fake_run
            ), mock.patch("packleader.jobs.output", return_value=PASS_RAW):
                code, out, err = _run_cli(
                    [
                        "judge",
                        "run",
                        paths["doc"],
                        "--source",
                        paths["source"],
                        "--root",
                        base,
                        "--worktree",
                        tree,
                    ]
                )
            self.assertEqual(code, 0)
            self.assertEqual(seen, ["one\ntwo\n"])
            entries = json.loads(
                history.history_file(base, paths["doc"]).read_text(encoding="utf-8")
            )
            self.assertTrue(entries[0]["ref"].endswith("tree as on disk"))
            snap, _ = fingerprint.snapshot(tree)
            self.assertEqual(entries[0]["sha"], snap)


if __name__ == "__main__":
    unittest.main()
