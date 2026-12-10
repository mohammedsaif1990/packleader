"""BL-50: `pl job start --expect <path>` (round 1, tests T1-T5)."""

import contextlib
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, jobs
from tests.support import temp_dir


def _mk_job(tmp, job_id="j-expect-1", out=b"", expect=None):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "argv": ["x"],
        "cwd": None,
        "started": time.time(),
    }
    if expect is not None:
        payload["expect"] = list(expect)
    (jobs_dir / (job_id + ".json")).write_text(
        json.dumps(payload),
        encoding="utf-8",
    )
    (jobs_dir / (job_id + ".out")).write_bytes(out)
    return job_id


def _read_job_json(tmp, job_id):
    path = Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class StartRecordsExpectTest(unittest.TestCase):
    def test_bl50_t1_start_records_expect(self):
        with temp_dir(prefix="pl-test-expect-t1-") as tmp:
            job_id = jobs.start(
                tmp, [sys.executable, "-c", "pass"], tag="e1",
                expect=["out.txt", "sub/*.md"],
            )
            data = _read_job_json(tmp, job_id)
            self.assertEqual(data["expect"], ["out.txt", "sub/*.md"])
            plain = jobs.start(
                tmp, [sys.executable, "-c", "pass"], tag="e1plain",
            )
            self.assertNotIn("expect", _read_job_json(tmp, plain))


class WatchMissingOutputTest(unittest.TestCase):
    def test_bl50_t2_watch_missing_output_fails(self):
        with temp_dir(prefix="pl-test-expect-t2-") as tmp:
            job_id = _mk_job(
                tmp, "j-exp-missing", out=b"ok\n",
                expect=["o1.txt", "o2.txt"],
            )
            (Path(tmp) / "o1.txt").write_text("one\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("missing output: o2.txt", events[0].line)

            (Path(tmp) / "o2.txt").write_text("two\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")
            self.assertIn("rc=0", events[0].line)

            json_mtime = (
                Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
            ).stat().st_mtime
            os.utime(
                Path(tmp) / "o2.txt",
                (json_mtime - 100.0, json_mtime - 100.0),
            )
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("missing output: o2.txt", events[0].line)


class RcAndNoExpectTest(unittest.TestCase):
    def test_bl50_t3_nonzero_rc_and_no_expect_unchanged(self):
        with temp_dir(prefix="pl-test-expect-t3-") as tmp:
            job_id = _mk_job(
                tmp, "j-exp-rc3", out=b"ok\n",
                expect=["o1.txt"],
            )
            (Path(tmp) / "o1.txt").write_text("one\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 3, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("rc=3", events[0].line)
            self.assertNotIn("missing output", events[0].line)

            plain_id = _mk_job(tmp, "j-exp-plain", out=b"ok\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, plain_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")


class BadExpectRefusedTest(unittest.TestCase):
    def test_bl50_t4_bad_expect_refused(self):
        with temp_dir(prefix="pl-test-expect-t4-") as tmp:
            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(
                    tmp, [sys.executable, "-c", "pass"], tag="badexp",
                    expect=[""],
                )
            self.assertIn("empty expect path", str(raised.exception))
            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(
                    tmp, [sys.executable, "-c", "pass"], tag="badexp",
                    expect="x",
                )
            self.assertIn(
                "expect must be a list of paths", str(raised.exception)
            )
            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(
                    tmp, [sys.executable, "-c", "pass"], tag="badexp",
                    host="h", expect=["x"],
                )
            self.assertIn("expect needs a local job", str(raised.exception))


class CliExpectRepeatableTest(unittest.TestCase):
    def test_bl50_t5_cli_expect_repeatable(self):
        with temp_dir(prefix="pl-test-expect-t5-") as tmp:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(
                    ["job", "start", "--root", tmp,
                     "--expect", "a.txt", "--expect", "b.txt",
                     "--", sys.executable, "-c", "pass"]
                )
            self.assertEqual(code, 0)
            first_line = out.getvalue().splitlines()[0]
            self.assertTrue(first_line.startswith("job="))
            job_id = first_line[len("job="):]
            self.assertEqual(
                _read_job_json(tmp, job_id)["expect"],
                ["a.txt", "b.txt"],
            )
            out2 = io.StringIO()
            with contextlib.redirect_stdout(out2):
                wait_code = cli.main(
                    ["wait", "--root", tmp, "--poll", "0.2", job_id]
                )
            self.assertEqual(wait_code, 1)
            self.assertIn("missing output: a.txt", out2.getvalue())


if __name__ == "__main__":
    unittest.main()
