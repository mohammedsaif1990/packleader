"""BL-191: a job on a busy machine gets a minute to start, and a dead one fails at once."""

import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from tests.support import temp_dir


class _Clock:
    """A clock that only moves when the code sleeps."""

    def __init__(self):
        self.now = 1000.0
        self.at = {}

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        for due in [d for d in self.at if d <= self.now]:
            self.at.pop(due)()


class JobStartLimitTest(unittest.TestCase):
    def _start(self, tmp, clock, poll):
        proc = mock.MagicMock(pid=999999)
        proc.poll.side_effect = poll
        with mock.patch.object(jobs, "_new_id", return_value="jbl191"), \
                mock.patch.object(jobs, "_write_pid_file"), \
                mock.patch.object(jobs, "stop") as stop, \
                mock.patch.object(jobs, "time", clock), \
                mock.patch.object(jobs.subprocess, "Popen", return_value=proc):
            try:
                return jobs.start(tmp, [sys.executable, "-c", "pass"]), stop
            except jobs.JobError as exc:
                return str(exc), stop

    @staticmethod
    def _out(tmp):
        return Path(tmp) / ".packleader" / "jobs" / "jbl191.out"

    def test_bl191_t1_slow_start_is_waited_for(self):
        with temp_dir(prefix="pl-test-bl191-t1-") as tmp:
            clock = _Clock()
            clock.at[1045.0] = lambda: self._out(tmp).write_bytes(b"")
            got, stop = self._start(tmp, clock, lambda: None)
            self.assertEqual(got, "jbl191")
            stop.assert_not_called()

    def test_bl191_t2_dead_process_fails_at_once(self):
        with temp_dir(prefix="pl-test-bl191-t2-") as tmp:
            clock = _Clock()
            got, _ = self._start(tmp, clock, lambda: 3)
            self.assertEqual(
                got,
                "job did not start: its process ended with rc=3, no jbl191.out",
            )
            self.assertEqual(clock.now, 1000.0)

    def test_bl191_t3_short_job_that_ended_has_started(self):
        with temp_dir(prefix="pl-test-bl191-t3-") as tmp:
            def _poll():
                self._out(tmp).write_bytes(b"")
                return 0

            got, stop = self._start(tmp, _Clock(), _poll)
            self.assertEqual(got, "jbl191")
            stop.assert_not_called()

    def test_bl191_t4_limit_stops_the_job_and_names_the_time(self):
        with temp_dir(prefix="pl-test-bl191-t4-") as tmp:
            clock = _Clock()
            got, stop = self._start(tmp, clock, lambda: None)
            self.assertEqual(
                got, "job did not start: no jbl191.out after 60 s"
            )
            stop.assert_called_once_with(tmp, "jbl191")
            self.assertGreaterEqual(clock.now, 1060.0)


if __name__ == "__main__":
    unittest.main()
