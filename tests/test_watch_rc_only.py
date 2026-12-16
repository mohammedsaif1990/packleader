"""BL-91: gate and verify jobs are judged by exit code only (T1-T5)."""

import unittest
from unittest import mock

from packleader import jobs
from tests.support import temp_dir
from tests.test_watch import _mk_job


class WatchRcOnlyTest(unittest.TestCase):
    def test_bl91_t1_gate_running_fatal_line_keeps_waiting(self):
        with temp_dir(prefix="pl-test-watch-rc-only-t1-") as tmp:
            job_id = _mk_job(
                tmp,
                job_id="j20261216-120000-gate-test",
                out=b"fatal: not a git repository\n",
            )
            with mock.patch.object(
                jobs,
                "state",
                side_effect=[
                    jobs.JobState("RUNNING", None, ""),
                    jobs.JobState("DONE", 0, ""),
                ],
            ) as state_mock:
                events = list(
                    jobs.watch(tmp, job_id, poll_s=60.0, sleep=lambda s: None)
                )
            self.assertFalse(any(e.kind == "FAILED" for e in events))
            self.assertEqual(events[-1].kind, "DONE")
            self.assertIn("rc=0", events[-1].line)
            self.assertGreaterEqual(state_mock.call_count, 2)

    def test_bl91_t2_gate_done_rc0_tail_fatal_is_done(self):
        with temp_dir(prefix="pl-test-watch-rc-only-t2-") as tmp:
            job_id = _mk_job(
                tmp,
                job_id="j20261216-120000-gate-test",
                out=b"ok\nfatal: quota exceeded\n",
            )
            with mock.patch.object(
                jobs,
                "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(tmp, job_id, poll_s=60.0, sleep=lambda s: None)
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")

    def test_bl91_t3_verify_red_and_retry_suffix(self):
        with temp_dir(prefix="pl-test-watch-rc-only-t3-") as tmp:
            for job_id in (
                "j20261216-120000-verify-red",
                "j20261216-120000-gate-unit-2",
            ):
                _mk_job(
                    tmp,
                    job_id=job_id,
                    out=b"Error: usage limit reached\n",
                )
                with mock.patch.object(
                    jobs,
                    "state",
                    return_value=jobs.JobState("DONE", 0, ""),
                ):
                    events = list(
                        jobs.watch(tmp, job_id, poll_s=60.0, sleep=lambda s: None)
                    )
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0].kind, "DONE")

    def test_bl91_t4_gate_rc_nonzero_still_fails(self):
        with temp_dir(prefix="pl-test-watch-rc-only-t4-") as tmp:
            job_id = _mk_job(
                tmp,
                job_id="j20261216-120000-gate-test",
                out=b"FAILED (failures=1)\n",
            )
            with mock.patch.object(
                jobs,
                "state",
                return_value=jobs.JobState("DONE", 1, ""),
            ):
                events = list(
                    jobs.watch(tmp, job_id, poll_s=60.0, sleep=lambda s: None)
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("rc=1", events[0].line)
            self.assertNotIn("matched", events[0].line)

    def test_bl91_t5_agent_job_keeps_regex(self):
        with temp_dir(prefix="pl-test-watch-rc-only-t5-") as tmp:
            job_id = _mk_job(
                tmp,
                job_id="j20261216-120000-implement",
                out=b"Error: usage limit reached\n",
            )
            with mock.patch.object(
                jobs,
                "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                events = list(
                    jobs.watch(tmp, job_id, poll_s=60.0, sleep=lambda s: None)
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("matched 'usage limit'", events[0].line)
            self.assertTrue(jobs._rc_only("j20261216-120000-gate-x"))
            self.assertFalse(jobs._rc_only("j-watch-1"))


if __name__ == "__main__":
    unittest.main()
