"""BL-42: DONE rc=0 scans only the tail and skips JSON verdicts."""

import json
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from tests.support import temp_dir
from tests.test_watch import _mk_job


class Bl42WatchTest(unittest.TestCase):
    def test_bl42_t1_running_pattern_names_match(self):
        with temp_dir(prefix="pl-test-bl42-t1-") as tmp:
            job_id = _mk_job(tmp, out=b"Error: usage limit reached\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("matched 'usage limit':", events[0].line)
            self.assertIn("Error: usage limit reached", events[0].line)

    def test_bl42_t2_done_rc0_early_pattern_is_done(self):
        with temp_dir(prefix="pl-test-bl42-t2-") as tmp:
            out = b"rate limit hit, retrying\n" + b"ok\n" * 50
            job_id = _mk_job(tmp, out=out)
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

    def test_bl42_t3_done_rc0_json_verdict_is_done(self):
        with temp_dir(prefix="pl-test-bl42-t3-") as tmp:
            out = (
                b"ok\n"
                + b'{"score": 9, "reason": "no unauthorized access, quota checks fine"}\n'
            )
            job_id = _mk_job(tmp, out=out)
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

    def test_bl42_t4_done_rc0_tail_pattern_is_failed(self):
        with temp_dir(prefix="pl-test-bl42-t4-") as tmp:
            job_id = _mk_job(tmp, out=b"ok\nfatal: quota exceeded\n")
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
            self.assertIn("matched 'fatal:'", events[0].line)

    def test_bl42_t5_done_rc3_fails_by_rc(self):
        with temp_dir(prefix="pl-test-bl42-t5-") as tmp:
            job_id = _mk_job(tmp, out=b"ok\n")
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
            self.assertNotIn("matched", events[0].line)

    def test_bl42_t6_host_done_rc0_early_pattern_is_done(self):
        with temp_dir(prefix="pl-test-bl42-t6-") as tmp:
            out = b"rate limit\n" + b"ok\n" * 50
            job_id = _mk_job(tmp, out=out)
            meta_path = Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["host"] = "h"
            meta["host_dir"] = None
            meta_path.write_text(json.dumps(meta), encoding="utf-8")
            from packleader import remote_win as _remote_win
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ), mock.patch.object(
                _remote_win, "fetch_out", return_value=None,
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


if __name__ == "__main__":
    unittest.main()
