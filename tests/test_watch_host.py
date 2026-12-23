"""Host-job watch retries short ssh drops (B6a-2b items W1-W2, tests T1-T3)."""

import json
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from tests.support import temp_dir


def _mk_host_job(tmp, job_id="j-watch-host-1", out=b""):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    (jobs_dir / (job_id + ".json")).write_text(
        json.dumps(
            {
                "argv": ["x"],
                "cwd": None,
                "started": time.time(),
                "host": "fakehost",
            }
        ),
        encoding="utf-8",
    )
    (jobs_dir / (job_id + ".pid")).write_text("123", encoding="utf-8")
    (jobs_dir / (job_id + ".out")).write_bytes(out)
    return job_id


class WatchHostRetryTest(unittest.TestCase):
    def test_b6a2b_t1_recovers_after_two_drops(self):
        with temp_dir(prefix="pl-test-watch-host-t1-") as tmp:
            job_id = _mk_host_job(tmp, out=b"")
            with mock.patch(
                "packleader.remote_win.state",
                side_effect=[
                    jobs.JobError("ssh fakehost: x"),
                    jobs.JobError("ssh fakehost: x"),
                    jobs.JobState("DONE", 0, ""),
                ],
            ) as state_mock, mock.patch(
                "packleader.remote_win.fetch_out", return_value=None
            ):
                events = list(
                    jobs.watch(
                        tmp,
                        job_id,
                        poll_s=60.0,
                        silent_min=float("inf"),
                        sleep=lambda s: None,
                    )
                )
            kinds = [e.kind for e in events]
            self.assertEqual(kinds[-1], "DONE")
            self.assertNotIn("DIED", kinds)
            self.assertEqual(state_mock.call_count, 3)

    def test_b6a2b_t2_lost_after_limit(self):
        with temp_dir(prefix="pl-test-watch-host-t2-") as tmp:
            job_id = _mk_host_job(tmp, out=b"")
            now = [0.0]

            def _clock():
                return now[0]

            def _sleep(s):
                now[0] += s

            with mock.patch(
                "packleader.remote_win.state",
                side_effect=jobs.JobError("ssh fakehost: connect failed"),
            ) as state_mock, mock.patch(
                "packleader.remote_win.fetch_out", return_value=None
            ):
                events = list(
                    jobs.watch(
                        tmp,
                        job_id,
                        poll_s=60.0,
                        silent_min=float("inf"),
                        sleep=_sleep,
                        clock=_clock,
                    )
                )
            self.assertEqual([e.kind for e in events], ["LOST"])
            self.assertIn(
                "host fakehost gave no answer for 15 min",
                events[0].line,
            )
            self.assertIn("connect failed", events[0].line)
            self.assertEqual(
                state_mock.call_count, jobs.HOST_LOST_S // 60 + 1
            )
            self.assertEqual(state_mock.call_count, 16)

    def test_b6a2b_t3_counter_reset_no_silent(self):
        with temp_dir(prefix="pl-test-watch-host-t3-") as tmp:
            job_id = _mk_host_job(tmp, out=b"")
            err = jobs.JobError("ssh fakehost: x")
            with mock.patch(
                "packleader.remote_win.state",
                side_effect=[
                    jobs.JobState("RUNNING", None, ""),
                    err,
                    err,
                    jobs.JobState("RUNNING", None, ""),
                    err,
                    err,
                    jobs.JobState("DONE", 0, ""),
                ],
            ) as state_mock, mock.patch(
                "packleader.remote_win.fetch_out", return_value=None
            ):
                events = list(
                    jobs.watch(
                        tmp,
                        job_id,
                        poll_s=60.0,
                        silent_min=2,
                        sleep=lambda s: None,
                    )
                )
            kinds = [e.kind for e in events]
            self.assertNotIn("SILENT", kinds)
            self.assertNotIn("DIED", kinds)
            self.assertEqual(kinds[-1], "DONE")
            self.assertEqual(state_mock.call_count, 7)


if __name__ == "__main__":
    unittest.main()
