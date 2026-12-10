"""BL-51: `pl job stop` marker makes `watch`/`wait` report STOPPED."""

import contextlib
import io
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, jobs
from tests.support import temp_dir


def _wait_state(root, job_id, names, timeout=20.0):
    deadline = time.time() + timeout
    current = None
    while True:
        current = jobs.state(root, job_id)
        if current.name in names:
            return current
        if time.time() >= deadline:
            raise AssertionError(
                "timed out waiting for %s, last=%r" % (names, current)
            )
        time.sleep(0.1)


def _mk_job(tmp, job_id="j-stopped-1", out=b"", host=None):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "argv": ["x"],
        "cwd": None,
        "started": time.time(),
    }
    if host is not None:
        payload["host"] = host
    (jobs_dir / (job_id + ".json")).write_text(
        json.dumps(payload), encoding="utf-8"
    )
    (jobs_dir / (job_id + ".out")).write_bytes(out)
    return job_id


class Bl51StoppedTest(unittest.TestCase):
    def test_bl51_t1_real_stop_reads_stopped(self):
        with temp_dir(prefix="pl-test-bl51-t1-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import time; time.sleep(60)"],
                tag="s1",
            )
            _wait_state(tmp, job_id, ("RUNNING",))
            self.assertTrue(jobs.stop(tmp, job_id))
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            self.assertTrue((jobs_dir / (job_id + ".stopped")).exists())
            events = list(
                jobs.watch(
                    tmp, job_id, poll_s=0.05, silent_min=float("inf")
                )
            )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "STOPPED")
            self.assertTrue(events[0].line.startswith("STOPPED "))
            self.assertEqual(jobs.EXIT_CODES["STOPPED"], 5)

    def test_bl51_t2_marker_beats_done_and_died(self):
        with temp_dir(prefix="pl-test-bl51-t2-") as tmp:
            job_id = _mk_job(tmp, "j-t2-marked", out=b"usage limit reached\n")
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            (jobs_dir / (job_id + ".stopped")).write_text(
                "%f\n" % time.time(), encoding="utf-8"
            )
            for current in (
                jobs.JobState("DONE", 0, ""),
                jobs.JobState("DONE", 1, ""),
                jobs.JobState("DIED", None, "no process"),
            ):
                with mock.patch.object(
                    jobs, "state", return_value=current
                ):
                    events = list(
                        jobs.watch(
                            tmp, job_id, poll_s=60.0,
                            sleep=lambda s: None,
                        )
                    )
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0].kind, "STOPPED")
                self.assertTrue(events[0].line.startswith("STOPPED "))

            plain_id = _mk_job(tmp, "j-t2-plain", out=b"ok\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "no process"),
            ):
                events = list(
                    jobs.watch(
                        tmp, plain_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")

    def test_bl51_t3_stop_not_running_writes_no_marker(self):
        with temp_dir(prefix="pl-test-bl51-t3-") as tmp:
            job_id = _mk_job(tmp, "j-t3-done")
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            (jobs_dir / (job_id + ".done")).write_text(
                "done\n", encoding="utf-8"
            )
            (jobs_dir / (job_id + ".rc")).write_text("0", encoding="utf-8")
            self.assertFalse(jobs.stop(tmp, job_id))
            self.assertFalse(
                (jobs_dir / (job_id + ".stopped")).exists()
            )

            host_id = _mk_job(tmp, "j-t3-host", host="h")
            (jobs_dir / (host_id + ".pid")).write_text(
                "123", encoding="utf-8"
            )
            runner = mock.Mock()
            runner.stop.return_value = False
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ), mock.patch.object(
                jobs, "_host_runner", return_value=runner
            ):
                self.assertFalse(jobs.stop(tmp, host_id))
            self.assertFalse(
                (jobs_dir / (host_id + ".stopped")).exists()
            )

    def test_bl51_t5_failed_stop_clears_marker(self):
        with temp_dir(prefix="pl-test-bl51-t5-") as tmp:
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            host_id = _mk_job(tmp, "j-t5-host", host="h")
            (jobs_dir / (host_id + ".pid")).write_text(
                "123", encoding="utf-8"
            )
            runner = mock.Mock()
            runner.stop.side_effect = jobs.JobError("boom")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ), mock.patch.object(
                jobs, "_host_runner", return_value=runner
            ):
                with self.assertRaises(jobs.JobError):
                    jobs.stop(tmp, host_id)
            self.assertFalse(
                (jobs_dir / (host_id + ".stopped")).exists()
            )

            local_id = _mk_job(tmp, "j-t5-local")
            (jobs_dir / (local_id + ".pid")).write_text(
                "123", encoding="utf-8"
            )
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ), mock.patch.object(
                jobs, "_read_pid_file", return_value=(True, 123, None)
            ), mock.patch.object(
                jobs, "pid_matches", return_value=True
            ), mock.patch.object(
                jobs.subprocess, "run", return_value=None
            ), mock.patch.object(
                jobs.os, "killpg", return_value=None, create=True
            ), mock.patch.object(
                jobs.time, "monotonic", side_effect=[0.0, 10.0]
            ):
                with self.assertRaises(jobs.JobError) as raised:
                    jobs.stop(tmp, local_id)
            self.assertIn("still running", str(raised.exception))
            self.assertFalse(
                (jobs_dir / (local_id + ".stopped")).exists()
            )

    def test_bl51_t4_cli_wait_exit_5(self):
        with temp_dir(prefix="pl-test-bl51-t4-") as tmp:
            job_id = _mk_job(tmp, "j-t4-stopped", out=b"ok\n")
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            (jobs_dir / (job_id + ".stopped")).write_text(
                "%f\n" % time.time(), encoding="utf-8"
            )
            out = io.StringIO()
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "no process"),
            ), contextlib.redirect_stdout(out):
                code = cli.main(
                    ["wait", "--root", tmp, "--poll", "0.2", job_id]
                )
            self.assertEqual(code, 5)
            lines = out.getvalue().strip().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("STOPPED"))


if __name__ == "__main__":
    unittest.main()
