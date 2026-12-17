"""BL-136d: stop an agent run whose model endpoint keeps failing."""

import unittest
from unittest import mock

from packleader import jobs
from packleader.agents import fallback, template

LINE = "retrying model turn in 120000ms (attempt 1/10): transport error"

DATA = {
    "agents": {"a": {"rw": ["x", "{prompt}"]}},
    "roles": {"implementer": {"agent": "a"}},
}

DATA2 = {
    "agents": {
        "a": {"rw": ["x", "{prompt}"]},
        "b": {"rw": ["x", "{prompt}"]},
    },
    "roles": {"implementer": {"agent": "a", "fallback": ["b"]}},
}


def _rising(step):
    box = {"t": 0.0}

    def clock():
        value = box["t"]
        box["t"] += step
        return value

    return clock


class Bl136dT1WatchStopsRunTest(unittest.TestCase):
    def test_t1_watch_stops_run(self):
        tpl = template.resolve("a", DATA)
        stopped = []

        def fake_state(root, job_id):
            if stopped:
                return jobs.JobState("DIED", None, "")
            return jobs.JobState("RUNNING", None, "")

        def fake_stop(root, job_id):
            stopped.append((root, job_id))
            return True

        calls = []

        def w(job_id):
            calls.append(job_id)
            return "why"

        with mock.patch.object(template, "run_agent", return_value="j1"):
            with mock.patch.object(template.jobs, "state", side_effect=fake_state):
                with mock.patch.object(template.jobs, "stop", side_effect=fake_stop) as m_stop:
                    res = template.run_and_wait(
                        "root",
                        tpl,
                        "rw",
                        workdir="/w",
                        prompt="go",
                        timeout_s=1000,
                        clock=_rising(20),
                        sleep=lambda s: None,
                        watch=w,
                        watch_every_s=30,
                    )
        self.assertEqual(calls, ["j1"])
        self.assertEqual(m_stop.call_count, 1)
        m_stop.assert_called_once_with("root", "j1")
        self.assertEqual(res.stopped_by, "why")
        self.assertFalse(res.timed_out)
        self.assertEqual(res.state, "DIED")


class Bl136dT2FastRunNeverWatchesTest(unittest.TestCase):
    def test_t2_fast_run_never_watches(self):
        tpl = template.resolve("a", DATA)
        states = [
            jobs.JobState("RUNNING", None, ""),
            jobs.JobState("DONE", 0, ""),
        ]
        calls = []

        def w(job_id):
            calls.append(job_id)
            return "why"

        with mock.patch.object(template, "run_agent", return_value="j1"):
            with mock.patch.object(template.jobs, "state", side_effect=states):
                with mock.patch.object(template.jobs, "stop") as m_stop:
                    res = template.run_and_wait(
                        "root",
                        tpl,
                        "rw",
                        workdir="/w",
                        prompt="go",
                        timeout_s=1000,
                        clock=_rising(5),
                        sleep=lambda s: None,
                        watch=w,
                        watch_every_s=30,
                    )
        self.assertEqual(calls, [])
        self.assertEqual(m_stop.call_count, 0)
        self.assertIsNone(res.stopped_by)


class Bl136dT3DefaultStoppedByTest(unittest.TestCase):
    def test_t3_default_stopped_by(self):
        self.assertIsNone(template.RunResult("j", "DONE", 0, 1.0, False).stopped_by)


class Bl136dT4TransportStallTest(unittest.TestCase):
    def test_t4_transport_stall(self):
        three = "\n".join([LINE, LINE, LINE])
        self.assertEqual(fallback.transport_stall(three), 3)
        blanks = LINE + "\n\n" + LINE + "\n   \n" + LINE
        self.assertEqual(fallback.transport_stall(blanks), 3)
        two = "\n".join([LINE, LINE])
        self.assertEqual(fallback.transport_stall(two), 0)
        trailing = "\n".join([LINE, LINE, LINE, "editing src/a.py"])
        self.assertEqual(fallback.transport_stall(trailing), 0)
        four = "start\n" + "\n".join([LINE, LINE, LINE, LINE])
        self.assertEqual(fallback.transport_stall(four), 4)


class Bl136dT5UnreachableStopsRoleTest(unittest.TestCase):
    def test_t5_unreachable_stops_role(self):
        stored = {}
        text = "\n".join([LINE, LINE, LINE])

        def fake_run_and_wait(*args, **kw):
            reason = kw["watch"]("j1")
            stored["reason"] = reason
            return template.RunResult("j1", "DIED", None, 1.0, False, reason)

        with mock.patch.object(template, "run_and_wait", side_effect=fake_run_and_wait):
            with mock.patch.object(fallback.jobs, "output", return_value=text):
                res = fallback.run_role(
                    "root",
                    DATA,
                    "implementer",
                    "rw",
                    workdir="/w",
                    prompt="p",
                )
        self.assertEqual(
            stored["reason"],
            "3 model turns in a row failed with a transport error",
        )
        self.assertEqual(res.outcome, "FAILED")
        self.assertEqual(
            res.detail,
            "a: stopped after 3 model turns in a row failed with a transport error; "
            "the model endpoint looks unreachable, check the network or the provider "
            "and run again",
        )
        self.assertEqual(res.attempts[-1].verdict, "unreachable")


class Bl136dT6FallbackToNextAgentTest(unittest.TestCase):
    def test_t6_fallback_to_next_agent(self):
        runs = [
            template.RunResult("j1", "DIED", None, 1.0, False, "x"),
            template.RunResult("j2", "DONE", 0, 1.0, False),
        ]
        with mock.patch.object(template, "run_and_wait", side_effect=runs):
            with mock.patch.object(fallback.jobs, "output", return_value=""):
                res = fallback.run_role(
                    "root",
                    DATA2,
                    "implementer",
                    "rw",
                    workdir="/w",
                    prompt="p",
                )
        self.assertEqual(res.outcome, "DONE")
        self.assertEqual(res.agent, "b")
        self.assertEqual([a.verdict for a in res.attempts], ["unreachable", "done"])


class Bl136dT7FailedDetailMentionsStallTest(unittest.TestCase):
    def test_t7_failed_detail_mentions_stall(self):
        text = "\n".join([LINE] * 10)
        with mock.patch.object(
            template,
            "run_and_wait",
            return_value=template.RunResult("j1", "DONE", 1, 1.0, False),
        ):
            with mock.patch.object(fallback.jobs, "output", return_value=text):
                res = fallback.run_role(
                    "root",
                    DATA,
                    "implementer",
                    "rw",
                    workdir="/w",
                    prompt="p",
                )
        self.assertEqual(
            res.detail,
            "a failed (state DONE, rc 1); its last 10 model turns failed "
            "with a transport error: the model endpoint looks unreachable",
        )


class Bl136dT8WatchFetchErrorTest(unittest.TestCase):
    def test_t8_watch_fetch_error(self):
        stored = {}

        def fake_run_and_wait(*args, **kw):
            stored["reason"] = kw["watch"]("j1")
            return template.RunResult("j1", "DONE", 0, 1.0, False)

        with mock.patch.object(template, "run_and_wait", side_effect=fake_run_and_wait):
            with mock.patch.object(
                fallback.jobs, "output", side_effect=jobs.JobError("gone")
            ):
                fallback.run_role(
                    "root",
                    DATA,
                    "implementer",
                    "rw",
                    workdir="/w",
                    prompt="p",
                )
        self.assertIsNone(stored["reason"])


if __name__ == "__main__":
    unittest.main()
