"""`pl drive judge|review|log` decide the loops by rule (BL-148d1)."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path

from packleader import cli
from packleader import drive
from tests.support import temp_dir


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _batch(tmp, name="b1"):
    batch = os.path.join(tmp, name)
    os.mkdir(batch)
    return batch


def _lines(out):
    return out.splitlines()


def _log_text(batch):
    return Path(os.path.join(batch, "drive.log")).read_text(
        encoding="ascii"
    )


class T1JudgeDecisionTest(unittest.TestCase):
    def test_t1_pass_at_minimum(self):
        self.assertEqual(
            drive.judge_decision([8], 8)["decision"], "pass"
        )
        self.assertEqual(
            drive.judge_decision([2, 9], 8)["decision"], "pass"
        )
        self.assertEqual(
            drive.judge_decision([8], 8)["why"],
            "score 8 is at least 8",
        )

    def test_t1_again_under_four_tries(self):
        for scores in ([7], [7, 7, 7], [3, 5, 6], [3, 5, 6, 6]):
            found = drive.judge_decision(scores, 8)
            self.assertEqual(found["decision"], "again", scores)
        self.assertEqual(
            drive.judge_decision([3, 5, 6], 8)["why"],
            "no pass yet (3 tried); judge again",
        )
        self.assertEqual(
            drive.judge_decision([3, 5, 6, 6], 8)["why"],
            "score 6 does not beat the best earlier score 6;"
            " judge again",
        )

    def test_t1_accept_beats_best(self):
        for scores in ([3, 5, 6, 7], [3, 5, 6, 6, 7]):
            found = drive.judge_decision(scores, 8)
            self.assertEqual(found["decision"], "accept", scores)
        self.assertEqual(
            drive.judge_decision([3, 5, 6, 7], 8)["why"],
            "score 7 beats the best earlier score 6 (4 tried);"
            " use this brief",
        )


class T2ReviewDecisionTest(unittest.TestCase):
    def test_t2_done(self):
        found = drive.review_decision([{"real": 0, "edge": 2}])
        self.assertEqual(found["decision"], "done")
        self.assertIn("2", found["why"])
        found = drive.review_decision(
            [{"real": 1}, {"real": 0, "edge": 0}]
        )
        self.assertEqual(found["decision"], "done")

    def test_t2_stall(self):
        found = drive.review_decision(
            [{"real": 3}, {"real": 3}, {"real": 4}]
        )
        self.assertEqual(found["decision"], "stall")
        self.assertIn("3, 3, 4", found["why"])

    def test_t2_fix(self):
        found = drive.review_decision(
            [{"real": 3}, {"real": 2}, {"real": 2}]
        )
        self.assertEqual(found["decision"], "fix")
        found = drive.review_decision([{"real": 3}, {"real": 3}])
        self.assertEqual(found["decision"], "fix")
        self.assertEqual(
            found["why"], "3 real finding(s) to fix in round 2"
        )


class T3JudgeLoopTest(unittest.TestCase):
    def test_t3_series_until_accept_then_new_series(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            for score in ("3", "5", "6"):
                code, out, err = _run(
                    [
                        "drive", "judge", batch,
                        "--score", score, "--min", "8",
                    ]
                )
                self.assertEqual(code, 0)
                self.assertEqual(err, "")
                self.assertEqual(_lines(out)[0], "judge: again")
            code, out, err = _run(
                ["drive", "judge", batch, "--score", "7",
                 "--min", "8"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0], "judge: accept")
            self.assertTrue(lines[1].startswith("why: "))
            self.assertIn("6", lines[1])
            code, out, err = _run(
                ["drive", "judge", batch, "--score", "4",
                 "--min", "8"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out),
                [
                    "judge: again",
                    "why: no pass yet (1 tried); judge again",
                ],
            )
            lines = _log_text(batch).splitlines()
            self.assertEqual(len(lines), 5)
            for line in lines:
                self.assertEqual(json.loads(line)["kind"], "judge")


class T4JudgeErrorsTest(unittest.TestCase):
    def test_t4_score_range(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            for score in ("11", "0"):
                code, out, err = _run(
                    [
                        "drive", "judge", batch,
                        "--score", score, "--min", "8",
                    ]
                )
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--score must be 1 to 10", err)

    def test_t4_missing_folder(self):
        with temp_dir() as tmp:
            missing = os.path.join(tmp, "nope")
            code, out, err = _run(
                ["drive", "judge", missing, "--score", "5",
                 "--min", "8"]
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("no such folder", err)

    def test_t4_default_min_is_8(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            root = os.path.join(tmp, "empty-root")
            os.mkdir(root)
            code, out, err = _run(
                ["drive", "judge", batch, "--score", "8",
                 "--root", root]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(_lines(out)[0], "judge: pass")

    def test_t4_min_range(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            for low in ("0", "11"):
                code, out, err = _run(
                    [
                        "drive", "judge", batch,
                        "--score", "5", "--min", low,
                    ]
                )
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--min must be 1 to 10", err)

    def test_t4_bad_score_line_skipped(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            Path(os.path.join(batch, "drive.log")).write_text(
                '{"kind": "judge", "score": "x"}\n',
                encoding="ascii",
                newline="\n",
            )
            code, out, err = _run(
                ["drive", "judge", batch, "--score", "3",
                 "--min", "8"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out),
                [
                    "judge: again",
                    "why: no pass yet (1 tried); judge again",
                ],
            )


class T5ReviewLoopTest(unittest.TestCase):
    def test_t5_fix_stall_then_done(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            code, out, err = _run(
                ["drive", "review", batch, "--real", "3",
                 "--edge", "1"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out),
                [
                    "review: fix",
                    "why: 3 real finding(s) to fix in round 1",
                ],
            )
            code, out, err = _run(
                ["drive", "review", batch, "--real", "3"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "review: fix")
            code, out, err = _run(
                ["drive", "review", batch, "--real", "4"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "review: stall")
            code, out, err = _run(
                ["drive", "review", batch, "--real", "0",
                 "--edge", "2"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(_lines(out)[0], "review: done")

    def test_t5_negative(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            code, out, err = _run(
                ["drive", "review", batch, "--real", "-1"]
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("must be 0 or more", err)


class T6LogTest(unittest.TestCase):
    def test_t6_log_lists_records(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            _run(
                ["drive", "review", batch, "--real", "3",
                 "--edge", "1"]
            )
            _run(["drive", "review", batch, "--real", "0"])
            code, out, err = _run(["drive", "log", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 2)
            for line in lines:
                self.assertIn("review", line)
                self.assertIn("real=", line)

    def test_t6_empty_log(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            code, out, err = _run(["drive", "log", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(out, "drive log: empty\n")

    def test_t6_bad_lines_skipped(self):
        with temp_dir() as tmp:
            batch = _batch(tmp)
            Path(os.path.join(batch, "drive.log")).write_text(
                "\nnot json\n", encoding="ascii", newline="\n"
            )
            code, out, err = _run(["drive", "log", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(out, "drive log: empty\n")


class T7ManualTest(unittest.TestCase):
    def test_t7_manual_names_judge_review_log(self):
        top = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )
        text = Path(os.path.join(top, "docs", "manual.md")).read_text(
            encoding="utf-8"
        )
        self.assertIn("pl drive judge BATCH --score N", text)
        self.assertIn(
            "`pl drive next`, `stop`, `resume`, `judge`,"
            " `review`, `log`",
            text,
        )


if __name__ == "__main__":
    unittest.main()
