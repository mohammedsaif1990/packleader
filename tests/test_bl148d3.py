"""`pl judge run` follows the no-cap judge loop rule (BL-148d3)."""

import contextlib
import hashlib
import io
import json
import unittest
from pathlib import Path

from packleader import cli
from packleader import drive
from packleader.judge import history
from tests.support import temp_dir
from tests.test_bl109 import _argv, _judge, _seed
from tests.test_bl148d1 import _batch, _run
from tests.test_judge_run import (
    FAIL_RAW,
    PASS_RAW,
    _run_cli,
    _write_repo,
    needs_git,
)
from tests.test_put import _put_setup

ROOT = Path(__file__).resolve().parent.parent


def _fail_entries(values):
    return [
        {
            "try": i + 1,
            "prompt_sha1": "seed-p%d" % (i + 1),
            "result": "fail",
            "computed": value,
        }
        for i, value in enumerate(values)
    ]


def _judge_history(paths):
    path = (
        history.state_dir(paths["root"], paths["doc"])
        / "history.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


@needs_git
class JudgeLoopTest(unittest.TestCase):
    def test_t1_fourth_try_runs_after_three_fails(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            paths = _write_repo(tmp)
            _seed(tmp, paths["doc"], _fail_entries([6, 6, 6]))
            code, out, err = _judge(
                _argv(paths), raw=PASS_RAW
            )[:3]
            self.assertEqual(code, 0)
            self.assertIn("judge try 4 of at least 3", out)
            self.assertIn("RESULT: ok 10", out)

    def test_t2_first_new_best_is_accepted(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            paths = _write_repo(tmp)
            _seed(tmp, paths["doc"], _fail_entries([4, 5, 5]))
            code, out, err = _judge(
                _argv(paths), raw=FAIL_RAW
            )[:3]
            self.assertEqual(code, 0)
            self.assertTrue(
                any(
                    line.startswith(
                        "RESULT: accepted 6 "
                        "(beats the best earlier score 5 "
                        "after 4 tries)"
                    )
                    for line in out.splitlines()
                )
            )
            found = _judge_history(paths)
            self.assertEqual(found[-1]["result"], "accepted")
            doc_sha1 = hashlib.sha1(
                Path(paths["doc"]).read_bytes()
            ).hexdigest()
            copy_path = (
                history.state_dir(paths["root"], paths["doc"])
                / ("doc_%s.md" % doc_sha1)
            )
            self.assertTrue(copy_path.is_file())

    def test_t3_repeat_best_is_not_accepted(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            paths = _write_repo(tmp)
            _seed(tmp, paths["doc"], _fail_entries([6, 6, 6]))
            code, out, err = _judge(
                _argv(paths), raw=FAIL_RAW
            )[:3]
            self.assertEqual(code, 1)
            self.assertIn("RESULT: fail judge 6", out)
            self.assertNotIn("NOTE stall", out)

    def test_t4_sixth_try_without_new_best_notes_stall(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            paths = _write_repo(tmp)
            _seed(
                tmp, paths["doc"], _fail_entries([6, 6, 6, 6, 6])
            )
            code, out, err = _judge(
                _argv(paths), raw=FAIL_RAW
            )[:3]
            self.assertEqual(code, 1)
            self.assertIn(
                "NOTE stall: 3 tries in a row with no new "
                "best score (best 6); judging goes on",
                out,
            )

    def test_t5_series_starts_after_last_ok(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            paths = _write_repo(tmp)
            entries = [
                {
                    "try": 1,
                    "prompt_sha1": "seed-q1",
                    "result": "ok",
                    "computed": 10,
                },
                {
                    "try": 2,
                    "prompt_sha1": "seed-q2",
                    "result": "fail",
                    "computed": 4,
                },
                {
                    "try": 3,
                    "prompt_sha1": "seed-q3",
                    "result": "fail",
                    "computed": 5,
                },
                {
                    "try": 4,
                    "prompt_sha1": "seed-q4",
                    "result": "fail",
                    "computed": 5,
                },
            ]
            _seed(tmp, paths["doc"], entries)
            code, out, err = _judge(
                _argv(paths), raw=FAIL_RAW
            )[:3]
            self.assertEqual(code, 0)
            self.assertIn(
                "RESULT: accepted 6 "
                "(beats the best earlier score 5 after 4 tries)",
                out,
            )


@needs_git
class PutAcceptedTest(unittest.TestCase):
    def test_t6_put_places_accepted_and_refuses_fail(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            repo, batch_dir, brief, sha, wt = _put_setup(tmp)
            argv = [
                "put", batch_dir, brief, "--worktree", "feat-a",
                "--root", repo,
            ]
            _seed(
                repo, brief,
                [{"result": "accepted", "doc_sha1": sha}],
            )
            code, out, err = _run_cli(argv)
            self.assertEqual(code, 0)
            self.assertIn("round 1 for app", out)
            _seed(
                repo, brief,
                [{"result": "fail", "doc_sha1": sha}],
            )
            code, out, err = _run_cli(argv)
            self.assertEqual(code, 2)
            self.assertIn("did not pass (fail)", err)


class ScoredAcceptedTest(unittest.TestCase):
    def test_t7_scored_counts_accepted(self):
        entries = history.scored(
            [{"result": "accepted"}, {"result": "unscorable"}]
        )
        self.assertEqual(len(entries), 1)


class DriveJudgeStallTest(unittest.TestCase):
    def test_t8_drive_judge_stall_note_and_record(self):
        with temp_dir(prefix="pl-test-bl148d3-") as tmp:
            batch = _batch(tmp)
            outs = []
            for _ in range(6):
                code, out, err = _run(
                    [
                        "drive", "judge", batch,
                        "--score", "6", "--min", "8",
                    ]
                )
                self.assertEqual(code, 0)
                outs.append(out)
            self.assertNotIn("stall:", outs[4])
            self.assertIn(
                "stall: 3 tries in a row with no new best score "
                "(best 6); judging goes on",
                outs[5],
            )
            records = drive.read_log(batch)
            self.assertEqual(records[-1].get("stall"), True)


class HelpAndDocsTest(unittest.TestCase):
    def test_t9_help_and_docs_name_the_rule(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                cli.main(["judge", "run", "--help"])
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, 0)
        self.assertIn("run again after 3 runs", out.getvalue())
        manual = (
            ROOT / "docs" / "manual.md"
        ).read_text(encoding="utf-8")
        self.assertIn("At least 3 tries for each document.", manual)
        self.assertNotIn("At most 3 tries", manual)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            "at least 3 tries, then the first try that beats "
            "every earlier score",
            readme,
        )


if __name__ == "__main__":
    unittest.main()
