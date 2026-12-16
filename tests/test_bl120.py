"""BL-120: an implement step left RUNNING by a dead job can be retried."""

import os
import unittest
from unittest import mock

from packleader import implement
from packleader import jobs
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_implement import _fresh_put, _run_cli, _step

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


def _set(batch, name, **fields):
    data = state.load(batch)
    state.set_step(data, "app", 1, name, **fields)
    state.save(batch, data)


def _steps(batch):
    data = state.load(batch)
    for rnd in data["members"]["app"]["rounds"]:
        if rnd["n"] == 1:
            return rnd["steps"]
    raise AssertionError("no round 1 for app")


class Bl120T1DeadJobTest(unittest.TestCase):
    def test_bl120_t1_dead_job_is_retried(self):
        with temp_dir(prefix="pl-test-bl120-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="RUNNING")
            _set(batch, "verify", ok=True)
            died = jobs.JobState("DIED", None, "no process")
            with mock.patch.object(implement.jobs, "state", return_value=died):
                with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                    code, out, _ = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 0)
            self.assertIn(
                "retry: the earlier try (job j-1) ended FAILED: "
                "job j-1 died before it finished (no process)",
                out,
            )
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "RUNNING")
            self.assertEqual(step["job"], "j-9")
            self.assertIsInstance(step["earlier_tries"], list)
            self.assertEqual(len(step["earlier_tries"]), 1)
            item = step["earlier_tries"][0]
            self.assertEqual(item["job"], "j-1")
            self.assertEqual(item["outcome"], "FAILED")
            self.assertEqual(
                item["detail"],
                "job j-1 died before it finished (no process)",
            )
            self.assertEqual(sorted(_steps(batch)), ["implement", "put"])


class Bl120T2EndedWithoutRecordingTest(unittest.TestCase):
    def test_bl120_t2_job_that_ended_without_recording_is_retried(self):
        with temp_dir(prefix="pl-test-bl120-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="RUNNING")
            _set(batch, "verify", ok=True)
            done = jobs.JobState("DONE", 0, "")
            with mock.patch.object(implement.jobs, "state", return_value=done):
                with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                    code, _, _ = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 0)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(len(step["earlier_tries"]), 1)
            self.assertEqual(
                step["earlier_tries"][0]["detail"],
                "job j-1 ended (exit code 0) without recording its result",
            )


class Bl120T3StillRefusedTest(unittest.TestCase):
    def test_bl120_t3_live_unknown_or_unrecorded_job_is_still_refused(self):
        with temp_dir(prefix="pl-test-bl120-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="RUNNING")
            running = jobs.JobState("RUNNING", None, "")
            with mock.patch.object(implement.jobs, "state", return_value=running) as st:
                with mock.patch.object(implement.jobs, "start", return_value="j-9") as started:
                    code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("already implemented", err)
            self.assertEqual(started.call_count, 0)
            st.assert_called_once_with(mock.ANY, "j-1")
        with temp_dir(prefix="pl-test-bl120-") as tmp2:
            root2, batch2 = _fresh_put(tmp2)
            _set(batch2, "implement", job="j-1", outcome="RUNNING")
            with mock.patch.object(
                implement.jobs, "state", side_effect=jobs.JobError("unknown job: j-1")
            ):
                with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                    code, _, err = _run_cli(["implement", batch2, "--root", root2])
            self.assertEqual(code, 2)
            self.assertIn("already implemented", err)
        with temp_dir(prefix="pl-test-bl120-") as tmp3:
            root3, batch3 = _fresh_put(tmp3)
            _set(batch3, "implement", outcome="RUNNING")
            with mock.patch.object(implement.jobs, "state") as st:
                with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                    code, _, err = _run_cli(["implement", batch3, "--root", root3])
            self.assertEqual(code, 2)
            self.assertIn("already implemented", err)
            self.assertEqual(st.call_count, 0)


class Bl120T4CommittedTest(unittest.TestCase):
    def test_bl120_t4_committed_round_with_dead_job_is_refused(self):
        with temp_dir(prefix="pl-test-bl120-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="RUNNING")
            _set(batch, "commit", sha="abc")
            died = jobs.JobState("DIED", None, "no process")
            with mock.patch.object(implement.jobs, "state", return_value=died):
                with mock.patch.object(implement.jobs, "start", return_value="j-9") as started:
                    code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("is already committed", err)
            self.assertEqual(started.call_count, 0)


class Bl120T5EndedTryTest(unittest.TestCase):
    def test_bl120_t5_ended_try_function(self):
        with mock.patch.object(implement.jobs, "state") as st:
            self.assertIsNone(
                implement._ended_try("r", {"outcome": "FAILED", "job": "j-1"})
            )
            self.assertIsNone(implement._ended_try("r", "x"))
            self.assertEqual(st.call_count, 0)
        died = jobs.JobState("DIED", None, "pid reused")
        with mock.patch.object(implement.jobs, "state", return_value=died):
            self.assertEqual(
                implement._ended_try("r", {"outcome": "RUNNING", "job": "j-1"}),
                "job j-1 died before it finished (pid reused)",
            )


if __name__ == "__main__":
    unittest.main()
