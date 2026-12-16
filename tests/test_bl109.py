"""BL-109: only judgements use tries; one state folder per document (round 1)."""

import hashlib
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents.template import RunResult
from packleader.judge import history
from packleader.judge import run
from tests.support import temp_dir
from tests.test_judge_parent import SPLIT_PARENT_V1, _run_split, _write
from tests.test_judge_run import (
    FAIL_RAW,
    PASS_RAW,
    _clean_doc,
    _run_cli,
    _write_repo,
    needs_git,
)
from tests.test_put import _put_setup


def _argv(paths, document=None):
    return [
        "judge",
        "run",
        document or paths["doc"],
        "--source",
        paths["source"],
        "--root",
        paths["root"],
    ]


def _entry(result, prompt):
    return {"try": 1, "prompt_sha1": prompt, "result": result}


def _seed(root, document, entries):
    target = history.state_dir(root, document)
    target.mkdir(parents=True, exist_ok=True)
    path = target / "history.json"
    path.write_text(
        json.dumps(entries, indent=2) + "\n", encoding="utf-8"
    )
    return path


def _judge(argv, raw=PASS_RAW, state="DONE"):
    if state == "DONE":
        result = RunResult("j1", "DONE", 0, 1.0, False)
    else:
        result = RunResult("j1", state, None, 5.0, True)
    with mock.patch(
        "packleader.agents.template.run_and_wait",
        return_value=result,
    ) as mock_run, mock.patch(
        "packleader.jobs.output", return_value=raw
    ):
        code, out, err = _run_cli(argv)
    return (code, out, err, mock_run)


@needs_git
class Bl109Test(unittest.TestCase):
    def test_bl109_t1_state_name(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            doc = os.path.join(tmp, "doc.md")
            self.assertEqual(history.state_name(tmp, doc), "doc")
            rel = "audit/01-a/brief_x_r1.md"
            want = "brief_x_r1-" + hashlib.sha1(
                rel.encode("utf-8")
            ).hexdigest()[:8]
            got = history.state_name(
                tmp, os.path.join(tmp, "audit", "01-a", "brief_x_r1.md")
            )
            self.assertEqual(got, want)
            other = history.state_name(
                tmp, os.path.join(tmp, "audit", "02-b", "brief_x_r1.md")
            )
            self.assertNotEqual(other, want)
            self.assertTrue(other.startswith("brief_x_r1-"))
            self.assertEqual(
                history.state_dir(tmp, doc),
                Path(tmp) / ".packleader" / "judge"
                / history.state_name(tmp, doc),
            )
            outside = os.path.join(
                os.path.dirname(tmp), "elsewhere", "doc.md"
            )
            self.assertRegex(
                history.state_name(tmp, outside), r"^doc-[0-9a-f]{8}$"
            )
            entries = history.scored(
                [
                    {"result": "ok"},
                    {"result": "unscorable"},
                    "x",
                    {"result": "fail"},
                    {"result": "job FAILED"},
                ]
            )
            self.assertEqual(len(entries), 2)
            self.assertEqual(history.SCORED, ("ok", "fail"))

    def test_bl109_t2_one_name_two_folders(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            paths = _write_repo(tmp)
            for name in ("a", "b"):
                (Path(tmp) / name).mkdir(parents=True, exist_ok=True)
            doc_a = os.path.join(tmp, "a", "brief_x_r1.md")
            doc_b = os.path.join(tmp, "b", "brief_x_r1.md")
            Path(doc_a).write_text(_clean_doc(), encoding="utf-8")
            Path(doc_b).write_text(_clean_doc(), encoding="utf-8")
            _seed(
                tmp,
                doc_a,
                [
                    _entry("ok", "p1"),
                    _entry("ok", "p2"),
                    _entry("ok", "p3"),
                ],
            )
            code, out, err, mock_run = _judge(_argv(paths, doc_b))
            self.assertEqual(code, 0)
            self.assertIn("judge try 1/3", out)
            history_b = json.loads(
                (history.state_dir(tmp, doc_b) / "history.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(len(history_b), 1)
            history_a = json.loads(
                (history.state_dir(tmp, doc_a) / "history.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(len(history_a), 3)
            self.assertFalse(
                (Path(tmp) / ".packleader" / "judge" / "brief_x_r1").exists()
            )
            code, out, err, mock_run = _judge(_argv(paths, doc_a))
            self.assertEqual(code, 3)
            self.assertIn("3 tries used on ", err)
            self.assertIn(doc_a, err)
            mock_run.assert_not_called()

    def test_bl109_t3_unreadable_reply_uses_no_try(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            paths = _write_repo(tmp)
            argv = _argv(paths)
            code, out, err, _mock = _judge(argv, raw="no json")
            self.assertEqual(code, 1)
            self.assertIn("RESULT: fail unscorable", out)
            self.assertIn(run.VOID_NOTE, out)
            code, out, err, _mock = _judge(argv, raw=PASS_RAW)
            self.assertEqual(code, 0)
            self.assertIn("judge try 1/3: job j1", out)
            self.assertIn("RESULT: ok", out)
            self.assertNotIn("unchanged prompt", err)
            found = json.loads(
                (Path(tmp) / ".packleader" / "judge" / "doc"
                 / "history.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                [entry["result"] for entry in found],
                ["unscorable", "ok"],
            )
            self.assertEqual(
                [entry["try"] for entry in found], [1, 1]
            )
            code, out, err, _mock = _judge(argv, raw=PASS_RAW)
            self.assertEqual(code, 2)
            self.assertIn("unchanged prompt", err)

    def test_bl109_t4_failed_job_uses_no_try(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            paths = _write_repo(tmp)
            first = Path(paths["doc"]).read_text(encoding="utf-8")
            argv = _argv(paths)
            code, out, err, _mock = _judge(argv, raw=PASS_RAW, state="FAILED")
            self.assertEqual(code, 1)
            self.assertIn("RESULT: fail job FAILED", out)
            self.assertIn(run.VOID_NOTE, out)
            code, out, err, _mock = _judge(argv, raw=FAIL_RAW)
            self.assertEqual(code, 1)
            self.assertIn("judge try 1/3", out)
            self.assertIn("RESULT: fail judge", out)
            self.assertNotIn(run.VOID_NOTE, out)
            found = json.loads(
                (Path(tmp) / ".packleader" / "judge" / "doc"
                 / "history.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                [entry["result"] for entry in found],
                ["job FAILED", "fail"],
            )
            self.assertEqual(
                [entry["try"] for entry in found], [1, 1]
            )
            with open(paths["doc"], "a", encoding="utf-8") as handle:
                handle.write("Extra line of notes.\n")
            code, out, err, _mock = _judge(argv, raw="no json")
            self.assertEqual(code, 1)
            self.assertIn(run.VOID_NOTE, out)
            Path(paths["doc"]).write_text(first, encoding="utf-8")
            code, out, err, _mock = _judge(argv, raw=PASS_RAW)
            self.assertEqual(code, 2)
            self.assertIn("unchanged prompt", err)
            found = json.loads(
                (Path(tmp) / ".packleader" / "judge" / "doc"
                 / "history.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(found), 3)

    def test_bl109_t5_three_runs_without_judgement_stop(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            paths = _write_repo(tmp)
            _seed(
                tmp,
                paths["doc"],
                [
                    _entry("unscorable", "p"),
                    _entry("unscorable", "p"),
                    _entry("unscorable", "p"),
                ],
            )
            argv = _argv(paths)
            code, out, err, mock_run = _judge(argv)
            self.assertEqual(code, 3)
            self.assertIn("3 runs in a row on ", err)
            self.assertIn("gave no judgement", err)
            mock_run.assert_not_called()
            found = json.loads(
                (history.state_dir(tmp, paths["doc"]) / "history.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(len(found), 3)
            code, out, err, _mock = _judge(argv + ["--extra-try"])
            self.assertEqual(code, 0)
            self.assertIn("judge try 1/3", out)
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            paths = _write_repo(tmp)
            _seed(
                tmp,
                paths["doc"],
                [
                    _entry("fail", "p1"),
                    _entry("unscorable", "p2"),
                    _entry("unscorable", "p3"),
                ],
            )
            code, out, err, _mock = _judge(_argv(paths))
            self.assertEqual(code, 0)
            self.assertIn("judge try 2/3", out)
        self.assertEqual(run.MAX_VOID, 3)

    def test_bl109_t6_judgements_still_count(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            paths = _write_repo(tmp)
            _seed(
                tmp,
                paths["doc"],
                [
                    _entry("ok", "p1"),
                    _entry("unscorable", "p2"),
                    _entry("ok", "p3"),
                    _entry("fail", "p4"),
                ],
            )
            argv = _argv(paths)
            code, out, err, mock_run = _judge(argv)
            self.assertEqual(code, 3)
            self.assertIn("3 tries used on ", err)
            mock_run.assert_not_called()
            code, out, err, _mock = _judge(argv + ["--extra-try"])
            self.assertEqual(code, 0)
            self.assertIn("judge try 4/3", out)

    def test_bl109_t7_put_reads_the_documents_own_history(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            repo, batch_dir, brief, sha, wt = _put_setup(tmp)
            _seed(repo, brief, [{"result": "fail", "doc_sha1": sha}])
            code, out, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("did not pass (fail)", err)
            _seed(repo, brief, [{"result": "ok", "doc_sha1": sha}])
            (Path(repo) / ".packleader" / "judge" / "brief_app_r1"
             / "history.json").unlink()
            code, out, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 0)
            self.assertIn("round 1 for app", out)

    def test_bl109_t8_split_check_reads_the_childs_own_history(self):
        with temp_dir(prefix="pl-test-bl109-") as tmp:
            parent = _write(tmp, "parent.md", SPLIT_PARENT_V1)
            (Path(tmp) / "sub").mkdir(parents=True, exist_ok=True)
            child = _write(
                os.path.join(tmp, "sub"),
                "c1.md",
                "Parent: ../parent.md\nCovers: S1\n\nbody\n",
            )
            _seed(
                tmp,
                child,
                [{"try": 1, "result": "ok", "parent_sha256": "0" * 64}],
            )
            code, out, err = _run_split(parent, [child], tmp)
            self.assertEqual(code, 1)
            self.assertIn("STALE: c1.md", out)
            shutil.rmtree(history.state_dir(tmp, child))
            old = Path(tmp) / ".packleader" / "judge" / "c1" / "history.json"
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_text(
                json.dumps(
                    [{"try": 1, "result": "ok", "parent_sha256": "0" * 64}]
                ) + "\n",
                encoding="utf-8",
            )
            code, out, err = _run_split(parent, [child], tmp)
            self.assertEqual(code, 1)
            self.assertIn("STALE: c1.md", out)
