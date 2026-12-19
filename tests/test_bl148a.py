"""`pl drive next|stop|resume` names the next pipeline step (BL-148a)."""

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
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _batch(tmp, steps):
    batch = os.path.join(tmp, "b1")
    os.mkdir(batch)
    data = state.load(batch)
    state.add_round(
        data,
        "app",
        brief="brief_app_r1.md",
        brief_sha1="s1",
        worktree="w1",
        branch="br1",
        base_sha="h1",
    )
    for name, fields in steps.items():
        state.set_step(data, "app", 1, name, **fields)
    state.save(batch, data)
    return batch


def _lines(out):
    return out.splitlines()


class T1PutTest(unittest.TestCase):
    def test_t1_folder_without_state_json_is_put(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0], "next: put")
            self.assertTrue(lines[1].startswith("command: "))
            self.assertIn("pl put", lines[1])
            self.assertIn("--worktree SLUG", lines[1])
            self.assertTrue(lines[2].startswith("why: "))


class T2ImplementWaitTest(unittest.TestCase):
    def test_t2_empty_round_is_implement(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {})
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: implement")
            self.assertEqual(
                lines[1],
                "command: pl implement %s --member app --round 1" % batch,
            )

    def test_t2_root_suffix(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {})
            code, out, _ = _run(["drive", "next", batch, "--root", "X"])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: implement")
            self.assertTrue(lines[1].endswith(" --root X"))

    def test_t2_failed_is_implement_again(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {"implement": {"outcome": "FAILED"}})
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: implement")
            self.assertIn("pl implement %s" % batch, lines[1])

    def test_t2_running_with_job_is_wait(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp, {"implement": {"outcome": "RUNNING", "job": "j1"}}
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: wait")
            self.assertEqual(lines[1], "command: pl wait j1")

    def test_t2_running_without_job_has_no_command(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {"implement": {"outcome": "RUNNING"}})
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: wait")
            self.assertEqual(lines[1], "command: -")


class T3RoundFixTest(unittest.TestCase):
    def test_t3_done_implement_is_round(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {"implement": {"outcome": "DONE"}})
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: round")
            self.assertTrue(
                lines[1].startswith(
                    "command: pl round %s --member app --round 1"
                    ' -m "MESSAGE"' % batch
                )
            )

    def test_t3_failed_verify_is_fix(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp,
                {
                    "implement": {"outcome": "DONE"},
                    "verify": {
                        "outcome": "fail",
                        "findings": [
                            {
                                "kind": "fail",
                                "text": "added line ends with CR",
                            }
                        ],
                    },
                },
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: fix")
            self.assertEqual(lines[1], "command: -")
            self.assertIn(
                "verify failed: added line ends with CR", lines[2]
            )

    def test_t3_failed_verify_without_detail(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp,
                {
                    "implement": {"outcome": "DONE"},
                    "verify": {"outcome": "fail"},
                },
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: fix")
            self.assertIn("verify failed: no detail", lines[2])

    def test_t3_ok_verify_is_round(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp,
                {
                    "implement": {"outcome": "DONE"},
                    "verify": {"outcome": "ok"},
                },
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "next: round")


class T4CommitReviewTriageDoneTest(unittest.TestCase):
    def test_t4_commit_is_review(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {"commit": {"sha": "abc"}})
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: review")
            self.assertEqual(lines[1], "command: -")

    def test_t4_review_is_triage(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp, {"commit": {"sha": "abc"}, "review": {}}
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: triage")
            self.assertEqual(lines[1], "command: -")

    def test_t4_triage_is_done(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp,
                {
                    "commit": {"sha": "abc"},
                    "review": {},
                    "triage": {},
                },
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: done")
            self.assertEqual(lines[1], "command: -")

    def test_t4_commit_without_sha_does_not_count(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp,
                {
                    "implement": {"outcome": "DONE"},
                    "commit": {},
                },
            )
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "next: round")


class T5StopResumeTest(unittest.TestCase):
    def test_t5_stop_resume_cycle(self):
        with temp_dir() as tmp:
            batch = _batch(
                tmp,
                {
                    "commit": {"sha": "abc"},
                    "review": {},
                    "triage": {},
                },
            )
            code, out, _ = _run(["drive", "stop", batch])
            self.assertEqual(code, 0)
            self.assertEqual(out, "drive: stopped %s\n" % batch)
            marker = os.path.join(batch, "drive.stop")
            text = Path(marker).read_text(encoding="ascii")
            self.assertTrue(text.endswith("\n"))
            self.assertEqual(text.count("\n"), 1)
            self.assertTrue(all(ord(c) < 128 for c in text))
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: stopped")
            self.assertEqual(lines[1], "command: -")
            code, out, _ = _run(["drive", "resume", batch])
            self.assertEqual(code, 0)
            self.assertEqual(out, "drive: resumed %s\n" % batch)
            self.assertFalse(os.path.exists(marker))
            code, out, _ = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(_lines(out)[0], "next: done")
            code, out, _ = _run(["drive", "resume", batch])
            self.assertEqual(code, 0)
            self.assertEqual(
                out, "drive: %s was not stopped\n" % batch
            )

    def test_t5_stop_missing_folder(self):
        with temp_dir() as tmp:
            missing = os.path.join(tmp, "nope")
            code, out, err = _run(["drive", "stop", missing])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("no such folder", err)


class T6JsonAndErrorsTest(unittest.TestCase):
    def test_t6_json_shape(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, {})
            code, out, _ = _run(["drive", "next", batch, "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(
                sorted(data.keys()),
                ["action", "command", "member", "round", "why"],
            )
            self.assertEqual(data["member"], "app")
            self.assertEqual(data["round"], 1)

    def test_t6_json_put_has_nulls(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            code, out, _ = _run(["drive", "next", batch, "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["action"], "put")
            self.assertIsNone(data["member"])
            self.assertIsNone(data["round"])

    def test_t6_bad_state_file(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            Path(os.path.join(batch, "state.json")).write_text(
                "{", encoding="utf-8", newline="\n"
            )
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn("bad state file", err)

    def test_t6_two_members_name_both(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            data = state.load(batch)
            for member in ("app", "web"):
                state.add_round(
                    data,
                    member,
                    brief="brief_%s_r1.md" % member,
                    brief_sha1="s1",
                    worktree="w1",
                    branch="br1",
                    base_sha="h1",
                )
            state.save(batch, data)
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            for member in ("app", "web"):
                idx = lines.index("member: %s" % member)
                self.assertEqual(lines[idx + 1], "next: implement")


if __name__ == "__main__":
    unittest.main()
