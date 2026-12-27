"""BL-239: a lost connection to the host does not end the run while the job may go on."""

import os
import unittest
from unittest import mock

from packleader import implement
from packleader.agents import fallback, template
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_agents import _basic_tpl
from tests.test_implement import _fresh_put, _run_cli
from tests.test_judge_run import needs_git

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _run(states, host="box", timeout_s=3600):
    """Run one job whose state reads give `states` in turn; the last one repeats."""
    clock = _Clock()
    left = list(states)

    def fake_state(root, job_id):
        item = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(item, Exception):
            raise item
        return item

    with mock.patch.object(template, "run_agent", return_value="j1"):
        with mock.patch.object(template.jobs, "state", side_effect=fake_state):
            return template.run_and_wait(
                "root", _basic_tpl(), "rw", workdir="/w", prompt="go", host=host,
                timeout_s=timeout_s, clock=clock, sleep=clock.sleep,
            )


class WaitTest(unittest.TestCase):
    def test_bl239_t1_host_that_stays_away_gives_lost(self):
        res = _run([template.jobs.JobError("ssh box: no answer in time")])
        self.assertEqual(res.state, "LOST")
        self.assertIn("no answer in time", res.detail)
        self.assertGreaterEqual(res.elapsed_s, 600)

    def test_bl239_t2_a_short_break_is_waited_out(self):
        broken = template.jobs.JobError("ssh box: no answer in time")
        res = _run([broken, broken, template.jobs.JobState("DONE", 0, "")])
        self.assertEqual((res.state, res.rc), ("DONE", 0))

    def test_bl239_t3_a_local_job_error_is_raised(self):
        with self.assertRaises(template.jobs.JobError):
            _run([template.jobs.JobError("bad job file")], host=None)


class FallbackTest(unittest.TestCase):
    def test_bl239_t4_lost_run_names_the_job_and_tries_no_other_agent(self):
        data = {"roles": {"implementer": {"agent": "muse", "fallback": ["claude"]}}}
        res = template.RunResult("j7", "LOST", None, 700.0, False, detail="ssh box: no answer in time")
        with mock.patch.object(fallback.template, "resolve", return_value=_basic_tpl()):
            with mock.patch.object(fallback.template, "run_and_wait", return_value=res) as ran:
                with mock.patch.object(fallback.jobs, "output", side_effect=fallback.jobs.JobError("no")):
                    got = fallback.run_role("root", data, "implementer", "rw", workdir="/w", prompt="go")
        self.assertEqual(ran.call_count, 1)
        self.assertEqual(got.outcome, "FAILED")
        self.assertIn("pl job stop j7", got.detail)
        self.assertEqual(got.attempts[-1].verdict, "lost")


def _failed_try(tmp, verdict):
    root, batch = _fresh_put(tmp)
    data = state.load(batch)
    state.set_step(
        data, "app", 1, "implement",
        outcome="FAILED", detail="muse: lost",
        attempts=[{"agent": "muse", "model": None, "verdict": verdict, "job": "j-9"}],
    )
    state.save(batch, data)
    return (root, batch)


@needs_git
class StartTest(unittest.TestCase):
    def _start(self, tmp, verdict, state_is):
        root, batch = _failed_try(tmp, verdict)
        with mock.patch.object(implement.jobs, "state", side_effect=[state_is]):
            with mock.patch.object(implement.jobs, "start", side_effect=implement.jobs.JobError("went on")) as started:
                code, _, err = _run_cli(["implement", batch, "--root", root])
        return code, err, started

    def test_bl239_t5_a_running_job_stops_the_next_try(self):
        with temp_dir(prefix="pl-test-bl239-t5-") as tmp:
            code, err, started = self._start(tmp, "lost", template.jobs.JobState("RUNNING", None, ""))
            self.assertEqual(code, 2)
            self.assertIn("job j-9 of the failed try may still be running", err)
            started.assert_not_called()

    def test_bl239_t6_a_lost_job_that_cannot_be_read_stops_the_next_try(self):
        with temp_dir(prefix="pl-test-bl239-t6-") as tmp:
            code, err, started = self._start(tmp, "lost", template.jobs.JobError("ssh box: no answer in time"))
            self.assertEqual(code, 2)
            self.assertIn("job j-9 of the failed try may still be running", err)
            started.assert_not_called()

    def test_bl239_t7_an_ended_job_does_not_stop_the_next_try(self):
        with temp_dir(prefix="pl-test-bl239-t7-") as tmp:
            _, err, started = self._start(tmp, "lost", template.jobs.JobState("DIED", None, "no process"))
            self.assertNotIn("may still be running", err)
            self.assertTrue(started.called)

    def test_bl239_t8_accept_waits_for_the_job_to_end(self):
        with temp_dir(prefix="pl-test-bl239-t8-") as tmp:
            root, batch = _failed_try(tmp, "lost")
            running = template.jobs.JobState("RUNNING", None, "")
            with mock.patch.object(implement.jobs, "state", return_value=running):
                code, _, err = _run_cli(["implement", batch, "--root", root, "--accept"])
            self.assertEqual(code, 2)
            self.assertIn("job j-9 of the failed try may still be running", err)


if __name__ == "__main__":
    unittest.main()
