"""`pl drive judge|review --from` read result files and record reviews (BL-148b)."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path

from packleader import cli
from packleader.pipeline import state
from tests.support import temp_dir


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def _batch(tmp, members, steps, name="b1"):
    batch = os.path.join(tmp, name)
    os.mkdir(batch)
    data = state.load(batch)
    if isinstance(members, str):
        members = [members]
    for member in members:
        state.add_round(
            data,
            member,
            brief="brief_%s_r1.md" % member,
            brief_sha1="s1",
            worktree="w1",
            branch="br1",
            base_sha="h1",
        )
        for step_name, fields in steps.items():
            state.set_step(data, member, 1, step_name, **fields)
    state.save(batch, data)
    return batch


def _lines(out):
    return out.splitlines()


def _log_records(batch):
    text = Path(os.path.join(batch, "drive.log")).read_text(encoding="ascii")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


class T1JudgeFromTest(unittest.TestCase):
    def test_t1_score_from_last_result_line(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            jout = os.path.join(tmp, "j.out")
            Path(jout).write_text(
                "model score 9 | ok\nCOMPUTED 9\nRESULT: ok 9\n",
                encoding="utf-8",
            )
            code, out, err = _run(["drive", "judge", batch, "--from", jout])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(_lines(out)[0], "judge: pass")
            records = _log_records(batch)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["score"], 9)

    def test_t1_fail_judge_zero_clamped_to_one(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b2")
            os.mkdir(batch)
            jout = os.path.join(tmp, "j0.out")
            Path(jout).write_text(
                "COMPUTED 0\nRESULT: fail judge 0\n",
                encoding="utf-8",
            )
            code, out, err = _run(["drive", "judge", batch, "--from", jout])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(_lines(out)[0], "judge: again")
            records = _log_records(batch)
            self.assertEqual(records[0]["score"], 1)

    def test_t1_accepted_score_recorded(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b3")
            os.mkdir(batch)
            jout = os.path.join(tmp, "j7.out")
            Path(jout).write_text(
                "RESULT: accepted 7 (beats the best earlier score 6 after 4 tries)\n",
                encoding="utf-8",
            )
            code, out, err = _run(["drive", "judge", batch, "--from", jout])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            records = _log_records(batch)
            self.assertEqual(records[0]["score"], 7)


class T2JudgeFromErrorsTest(unittest.TestCase):
    def test_t2_no_score_in_last_result(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            jout = os.path.join(tmp, "j.out")
            Path(jout).write_text(
                "COMPUTED 0\nRESULT: fail unscorable (output: bad)\n",
                encoding="utf-8",
            )
            code, out, err = _run(["drive", "judge", batch, "--from", jout])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn(
                "the judge gave no score (RESULT: fail unscorable (output: bad)); judge again",
                err,
            )
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))

    def test_t2_no_result_line(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            jout = os.path.join(tmp, "j.out")
            Path(jout).write_text("nothing here\n", encoding="utf-8")
            code, out, err = _run(["drive", "judge", batch, "--from", jout])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("no RESULT line in", err)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))

    def test_t2_missing_file(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            code, out, err = _run(
                ["drive", "judge", batch, "--from", os.path.join(tmp, "nope.out")]
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("cannot read the judge output", err)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))

    def test_t2_score_and_from_together(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            jout = os.path.join(tmp, "j.out")
            Path(jout).write_text("RESULT: ok 5\n", encoding="utf-8")
            code, out, err = _run(
                ["drive", "judge", batch, "--score", "5", "--from", jout]
            )
            self.assertEqual(code, 2)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))


class T3ReviewFromTest(unittest.TestCase):
    FINDINGS = {
        "findings": [
            {"severity": "Major", "visible": True},
            {"severity": "Critical"},
            {"severity": "Minor", "visible": True},
            {"severity": "Major", "visible": False},
            {"severity": "minor"},
            "x",
        ],
        "mode_hidden": [{"severity": "Critical"}],
    }

    def test_t3_counts_from_review_json(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            rjson = os.path.join(tmp, "r.json")
            Path(rjson).write_text(json.dumps(self.FINDINGS), encoding="utf-8")
            code, out, err = _run(["drive", "review", batch, "--from", rjson])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out),
                [
                    "review: fix",
                    "why: 3 real finding(s) to fix in round 1",
                ],
            )
            records = _log_records(batch)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["real"], 3)
            self.assertEqual(records[0]["edge"], 2)

    def test_t3_bad_json(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            rjson = os.path.join(tmp, "r.json")
            Path(rjson).write_text("{", encoding="utf-8")
            code, out, err = _run(["drive", "review", batch, "--from", rjson])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("cannot read the review result", err)
            self.assertIn("not valid JSON", err)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))

    def test_t3_edge_and_from_together(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            rjson = os.path.join(tmp, "r.json")
            Path(rjson).write_text(json.dumps(self.FINDINGS), encoding="utf-8")
            code, out, err = _run(
                ["drive", "review", batch, "--from", rjson, "--edge", "1"]
            )
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("--edge cannot be used with --from", err)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))


class T4ReviewRecordsDoneTest(unittest.TestCase):
    def test_t4_done_review_recorded_on_round(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, ["app"], {"commit": {"sha": "abc"}})
            code, out, err = _run(
                ["drive", "review", batch, "--real", "0", "--edge", "2"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out),
                [
                    "review: done",
                    "why: no real finding left; log 2 edge finding(s) to the backlog",
                    "state: recorded review and triage for member app round 1",
                ],
            )
            data = state.load(batch)
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(
                rnd["steps"]["review"]["real"], 0
            )
            self.assertEqual(rnd["steps"]["review"]["edge"], 2)
            self.assertEqual(rnd["steps"]["review"]["decision"], "done")
            self.assertEqual(rnd["steps"]["triage"]["edge"], 2)
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "next: done")


class T5ReviewRecordsFixTest(unittest.TestCase):
    def test_t5_fix_then_stall(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, ["app"], {"commit": {"sha": "abc"}})
            code, out, err = _run(["drive", "review", batch, "--real", "3"])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out)[2],
                "state: recorded review for member app round 1",
            )
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: fix")
            self.assertEqual(lines[1], "command: -")
            self.assertIn(
                "review found 3 real finding(s); write a fix brief and pl put it as a new round",
                lines[2],
            )
            code, out, err = _run(["drive", "review", batch, "--real", "3"])
            self.assertEqual(code, 0)
            code, out, err = _run(["drive", "review", batch, "--real", "4"])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "review: stall")
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "next: fix")
            self.assertIn("stall noted", _lines(out)[2])


class T6ReviewRefusalsTest(unittest.TestCase):
    def test_t6_uncommitted_round_refused(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, ["app"], {})
            code, out, err = _run(["drive", "review", batch, "--real", "1"])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("round 1 of member app is not committed", err)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))

    def test_t6_member_required_and_named_member(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp, ["app", "web"], {"commit": {"sha": "abc"}}
            )
            code, out, err = _run(["drive", "review", batch, "--real", "1"])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("--member is required", err)
            self.assertFalse(os.path.exists(os.path.join(batch, "drive.log")))
            code, out, err = _run(
                ["drive", "review", batch, "--real", "1", "--member", "web"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            data = state.load(batch)
            web = data["members"]["web"]["rounds"][0]
            self.assertEqual(web["steps"]["review"]["real"], 1)
            app = data["members"]["app"]["rounds"][0]
            self.assertNotIn("review", app["steps"])


class T7LegacyAndManualTest(unittest.TestCase):
    def test_t7_empty_folder_legacy_path(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            code, out, err = _run(
                ["drive", "review", batch, "--real", "3", "--edge", "1"]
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
            self.assertFalse(os.path.exists(os.path.join(batch, "state.json")))

    def test_t7_manual_names_from_files(self):
        text = Path("docs/manual.md").read_text(encoding="utf-8")
        self.assertIn("pl drive judge BATCH --from FILE", text)
        self.assertIn("pl drive review BATCH --from FILE", text)


class T8SecondReviewReplacesTest(unittest.TestCase):
    def test_t8_rereview_replaces_triage_with_fix(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, ["app"], {"commit": {"sha": "abc"}})
            code, out, err = _run(
                ["drive", "review", batch, "--real", "0"]
            )
            self.assertEqual(code, 0)
            code, out, err = _run(
                ["drive", "review", batch, "--real", "2"]
            )
            self.assertEqual(code, 0)
            data = state.load(batch)
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["steps"]["review"]["decision"], "fix")
            self.assertNotIn("triage", rnd["steps"])
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "next: fix")
