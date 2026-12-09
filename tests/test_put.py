"""`pl put` places a judged brief in a member worktree and opens a round (B5a-3)."""

import contextlib
import hashlib
import io
import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader.agents.template import RunResult
from tests.support import temp_dir
from tests.test_judge_run import PASS_RAW, _write_repo
from tests.test_worktree import _repo


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _put_setup(tmp):
    """Add worktree `feat-a`, a brief, and a matching judge history."""
    repo = _repo(tmp)
    code, _, _ = _run_cli(["worktree", "add", "feat-a", "--root", repo])
    assert code == 0
    batch_dir = Path(repo) / "audit" / "01-x"
    batch_dir.mkdir(parents=True, exist_ok=True)
    brief = batch_dir / "brief_app_r1.md"
    brief.write_text("# brief\n\nDo it.\n", encoding="utf-8")
    sha = hashlib.sha1(brief.read_bytes()).hexdigest()
    hist_dir = Path(repo) / ".packleader" / "judge" / "brief_app_r1"
    hist_dir.mkdir(parents=True, exist_ok=True)
    (hist_dir / "history.json").write_text(
        json.dumps([{"result": "ok", "doc_sha1": sha}]) + "\n",
        encoding="utf-8",
    )
    wt = Path(repo).resolve().parent / "my repo-wt" / "feat-a"
    return repo, str(batch_dir), str(brief), sha, wt


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


@needs_git
class PutTest(unittest.TestCase):
    def test_b5a3_t1_put_opens_round(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, _sha, wt = _put_setup(tmp)
            code, out, _ = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 0)
            self.assertIn("round 1 for app in ", out)
            self.assertIn("brief .packleader/run/brief_app_r1.md", out)
            self.assertIn("prompt: Read .packleader/run/brief_app_r1.md", out)
            self.assertEqual(
                (wt / ".packleader" / "run" / "brief_app_r1.md").read_bytes(),
                Path(brief).read_bytes(),
            )
            data = json.loads(
                (Path(batch_dir) / "state.json").read_text(encoding="utf-8")
            )
            rounds = data["members"]["app"]["rounds"]
            self.assertEqual(len(rounds), 1)
            self.assertEqual(rounds[0]["n"], 1)
            self.assertEqual(
                rounds[0]["steps"]["put"]["dest"],
                ".packleader/run/brief_app_r1.md",
            )
            tracker = (Path(batch_dir) / "tracker.md").read_text(encoding="utf-8")
            self.assertIn("<!-- pl:state begin -->", tracker)
            code, out, _ = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 0)
            self.assertIn("round 2 for app", out)

    def test_b5a3_t2_no_history(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            (Path(repo) / ".packleader" / "judge" / "brief_app_r1"
             / "history.json").unlink()
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("has no judge history", err)

    def test_b5a3_t2_failed_last_try(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, sha, _wt = _put_setup(tmp)
            (Path(repo) / ".packleader" / "judge" / "brief_app_r1"
             / "history.json").write_text(
                json.dumps([{"result": "fail", "doc_sha1": sha}]) + "\n",
                encoding="utf-8",
            )
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("did not pass (fail)", err)

    def test_b5a3_t2_old_history(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            (Path(repo) / ".packleader" / "judge" / "brief_app_r1"
             / "history.json").write_text(
                json.dumps([{"result": "ok"}]) + "\n",
                encoding="utf-8",
            )
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("judged by an older pl", err)

    def test_b5a3_t2_changed_brief(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            with open(brief, "a", encoding="utf-8") as handle:
                handle.write("More notes.\n")
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("changed since its last judge try", err)

    def test_b5a3_t3_missing_worktree(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "nope",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("no worktree nope under", err)
            self.assertIn("run pl worktree add nope", err)

    def test_b5a3_t4_judge_run_writes_doc_sha1(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            paths = _write_repo(tmp)
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, _ = _run_cli(
                    ["judge", "run", paths["doc"], "--source", paths["source"],
                     "--root", tmp]
                )
            self.assertEqual(code, 0)
            history = json.loads(
                (Path(tmp) / ".packleader" / "judge" / "doc"
                 / "history.json").read_text(encoding="utf-8")
            )
            want = hashlib.sha1(
                Path(paths["doc"]).read_bytes()).hexdigest()
            self.assertEqual(history[-1]["doc_sha1"], want)
