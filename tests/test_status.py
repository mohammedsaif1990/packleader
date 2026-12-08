"""`pl status` footer data (BL-37, tests T1-T5)."""

import contextlib
import io
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import jobs
from tests.support import temp_dir


def _write_job(tmp, job_id, argv=None, started=None, host=None):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    if argv is None:
        argv = ["echo", "hi"]
    if started is None:
        started = time.time()
    payload = {"argv": list(argv), "cwd": None, "started": started}
    if host is not None:
        payload["host"] = host
    (jobs_dir / (job_id + ".json")).write_text(
        json.dumps(payload), encoding="utf-8"
    )
    return jobs_dir


def _mk_running(tmp, job_id, argv=None, started=None):
    jobs_dir = _write_job(tmp, job_id, argv=argv, started=started)
    (jobs_dir / (job_id + ".pid")).write_text(
        "%d\n" % os.getpid(), encoding="utf-8"
    )
    return job_id


def _mk_done(tmp, job_id, rc=0, argv=None, started=None):
    jobs_dir = _write_job(tmp, job_id, argv=argv, started=started)
    (jobs_dir / (job_id + ".done")).write_text("", encoding="utf-8")
    (jobs_dir / (job_id + ".rc")).write_text(
        "%d\n" % rc, encoding="utf-8"
    )
    return job_id


def _run_status(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


class StatusSeenTest(unittest.TestCase):
    def test_bl37_t1_running_done_seen_peek(self):
        with temp_dir(prefix="pl-test-bl37-t1-") as tmp:
            _mk_running(tmp, "j20261208-100000-a", argv=["echo", "hi"])
            _mk_done(tmp, "j20261208-090000-b", rc=0, argv=["make", "x"])
            code, text = _run_status("status", "--root", tmp)
            self.assertEqual(code, 0)
            self.assertIn(
                "j20261208-100000-a RUNNING since", text
            )
            self.assertIn("j20261208-090000-b DONE rc=0", text)
            self.assertIn("Ongoing:", text)
            code, text = _run_status("status", "--root", tmp)
            self.assertEqual(code, 0)
            done_block = text.split("Ongoing:")[0]
            self.assertIn("Done:", done_block)
            self.assertIn("  none", done_block)
            self.assertNotIn("j20261208-090000-b", done_block)
            (Path(tmp) / ".packleader" / "jobs" / ".status_seen").unlink()
            code, text = _run_status(
                "status", "--root", tmp, "--peek"
            )
            self.assertEqual(code, 0)
            self.assertIn("j20261208-090000-b DONE rc=0", text)
            self.assertFalse(
                (Path(tmp) / ".packleader" / "jobs" / ".status_seen").exists()
            )


class StatusUnknownTest(unittest.TestCase):
    def test_bl37_t2_unknown_from_job_error(self):
        with temp_dir(prefix="pl-test-bl37-t2-") as tmp:
            _write_job(tmp, "j20261208-100000-ssh", argv=["echo", "hi"])
            real_state = jobs.state

            def _fake_state(root, job_id):
                if job_id == "j20261208-100000-ssh":
                    raise jobs.JobError("ssh x: down")
                return real_state(root, job_id)

            with mock.patch.object(jobs, "state", side_effect=_fake_state):
                code, text = _run_status("status", "--root", tmp)
            self.assertEqual(code, 0)
            self.assertIn("j20261208-100000-ssh UNKNOWN", text)
            self.assertIn("ssh x: down", text)
            ongoing_block = text.split("Ongoing:")[1]
            self.assertIn("UNKNOWN", ongoing_block)


class StatusManyDoneTest(unittest.TestCase):
    def test_bl37_t3_twenty_five_finished_truncates(self):
        with temp_dir(prefix="pl-test-bl37-t3-") as tmp:
            for i in range(25):
                _mk_done(
                    tmp, "j20261208-%06d-t3" % (90000 + i), rc=0,
                )
            code, text = _run_status("status", "--root", tmp)
            self.assertEqual(code, 0)
            done_block = text.split("Ongoing:")[0]
            self.assertIn("  (+5 older)", done_block)
            job_lines = [
                line
                for line in done_block.splitlines()
                if "DONE rc=0" in line
            ]
            self.assertEqual(len(job_lines), 20)
            self.assertNotIn("j20261208-090000-t3 DONE", done_block)
            code, text = _run_status("status", "--root", tmp)
            self.assertEqual(code, 0)
            done_block = text.split("Ongoing:")[0]
            self.assertIn("  none", done_block)
            self.assertNotIn("(+5 older)", done_block)


class StatusBacklogTest(unittest.TestCase):
    def test_bl37_t4_backlog_present_missing_absent(self):
        with temp_dir(prefix="pl-test-bl37-t4-") as tmp:
            _mk_done(tmp, "j20261208-090000-b", rc=0)
            backlog = Path(tmp) / "backlog.md"
            backlog.write_text(
                "".join(
                    "- [ ] task %d %s\n" % (i, "x" * 120)
                    for i in range(7)
                )
                + "- [x] done one\n",
                encoding="utf-8",
            )
            code, text = _run_status(
                "status", "--root", tmp, "--backlog", str(backlog)
            )
            self.assertEqual(code, 0)
            self.assertIn("Left:", text)
            left_block = text.split("Left:")[1]
            left_lines = [
                line
                for line in left_block.splitlines()
                if line.startswith("  ") and line.strip()
            ]
            self.assertEqual(len(left_lines), 5)
            self.assertIn("task 0", left_lines[0])
            self.assertNotIn("task 5", text.split("Left:")[1])
            self.assertNotIn("done one", text)
            for line in left_lines:
                self.assertLessEqual(len(line.strip()), 100)
            missing = os.path.join(tmp, "nope.md")
            code, text = _run_status(
                "status", "--root", tmp, "--backlog", missing,
                "--peek",
            )
            self.assertEqual(code, 0)
            self.assertIn("left: cannot read %s" % missing, text)
            code, text = _run_status("status", "--root", tmp, "--peek")
            self.assertEqual(code, 0)
            self.assertNotIn("Left:", text)


class StatusJsonTest(unittest.TestCase):
    def test_bl37_t5_json_shape(self):
        with temp_dir(prefix="pl-test-bl37-t5-") as tmp:
            started = time.time()
            _mk_running(
                tmp, "j20261208-100000-a", argv=["echo", "hi"],
                started=started,
            )
            code, text = _run_status("status", "--root", tmp, "--json")
            self.assertEqual(code, 0)
            payload = json.loads(text)
            self.assertEqual(
                sorted(payload.keys()), ["done", "left", "ongoing"]
            )
            self.assertEqual(payload["left"], [])
            running = [
                item
                for item in payload["ongoing"]
                if item["id"] == "j20261208-100000-a"
            ]
            self.assertEqual(len(running), 1)
            self.assertEqual(running[0]["tag"], "a")
            self.assertIsInstance(running[0]["started"], float)


if __name__ == "__main__":
    unittest.main()
