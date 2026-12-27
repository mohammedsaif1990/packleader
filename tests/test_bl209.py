"""BL-209: a stopped implement job does not leave its round "still RUNNING"."""

import os
import unittest
from unittest import mock

from packleader import drive, jobs
from packleader.pipeline import rounds, state
from tests.support import temp_dir
from tests.test_bl120 import _set
from tests.test_implement import _fresh_put, _run_cli

_ENV = None
_DIED = jobs.JobState("DIED", None, "no process")
_RUNNING = jobs.JobState("RUNNING", None, "")
_STEPS = {"implement": {"job": "j-1", "outcome": "RUNNING"}}


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


class RefusalTest(unittest.TestCase):
    def test_bl209_t1_a_dead_job_is_named_failed_with_the_way_on(self):
        with mock.patch.object(rounds.jobs, "state", return_value=_DIED):
            text = rounds.implement_refusal(_STEPS, 1, "app", "r")
        self.assertEqual(
            text,
            "round 1 of app: the implement step FAILED (job j-1 died before it finished (no process)); "
            "run pl implement again to retry it, or pl implement --accept to keep work you have checked "
            "(--accept needs the report .packleader/run/report_app_r1.md; write it first if there is none)",
        )

    def test_bl209_t2_a_live_job_and_a_call_without_root_still_wait(self):
        with mock.patch.object(rounds.jobs, "state", return_value=_RUNNING):
            live = rounds.implement_refusal(_STEPS, 1, "app", "r")
        with mock.patch.object(rounds.jobs, "state", return_value=_DIED):
            no_root = rounds.implement_refusal(_STEPS, 1, "app")
        for text in (live, no_root):
            self.assertIn("still RUNNING (job j-1); wait for it to end", text)

    def test_bl209_t3_commit_names_the_way_on(self):
        with temp_dir(prefix="pl-test-bl209-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="RUNNING")
            with mock.patch.object(rounds.jobs, "state", return_value=_DIED):
                code, _, err = _run_cli(["commit", batch, "-m", "message", "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("pl implement --accept", err)

    def test_bl209_t4_drive_says_implement_not_wait(self):
        with temp_dir(prefix="pl-test-bl209-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="RUNNING")
            rnd = rounds.find_round(state.load(batch), "app", 1)
            found = {}
            for name, value in (("dead", _DIED), ("live", _RUNNING)):
                with mock.patch.object(rounds.jobs, "state", return_value=value):
                    found[name] = drive.next_step(batch, "app", 1, rnd, False, root)
            self.assertEqual(found["dead"]["action"], "implement")
            self.assertIn("--accept", found["dead"]["why"])
            self.assertEqual(found["live"]["action"], "wait")


if __name__ == "__main__":
    unittest.main()
