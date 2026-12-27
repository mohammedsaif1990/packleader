"""BL-232: suspended time does not count against a job's limit, and a stopped job says so."""

import os
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs, remote_win
from packleader.agents import template
from packleader.agents.template import RunResult
from tests.support import temp_dir
from tests.test_agents import _basic_tpl
from tests.test_judge_run import _run_cli, _write_repo, needs_git
from tests.test_remote_win import FAKE_HOST, _FakeCwd

RUNNING = jobs.JobState("RUNNING", None, "")
DONE = jobs.JobState("DONE", 0, "")


class _Clock:
    """A clock that a pause moves forward; the first pauses take as long as *pauses* says."""

    def __init__(self, pauses=()):
        self.now = 0.0
        self.pauses = list(pauses)

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += self.pauses.pop(0) if self.pauses else seconds


def _wait(clock, states, limit):
    with mock.patch.object(template, "run_agent", return_value="j1"), mock.patch.object(
        template.jobs, "state", side_effect=states
    ), mock.patch.object(template.jobs, "stop", return_value=True) as stopped:
        res = template.run_and_wait(
            "root", _basic_tpl(), "rw", workdir="/w", prompt="go",
            timeout_s=limit, clock=clock, sleep=clock.sleep,
        )
    return res, stopped.call_count


class Bl232Test(unittest.TestCase):
    def test_bl232_t1_a_suspended_machine_does_not_use_up_the_limit(self):
        res, stops = _wait(_Clock([18000]), [RUNNING, RUNNING, DONE], 600)
        self.assertEqual((res.state, res.timed_out, stops), ("DONE", False, 0))
        self.assertLess(res.elapsed_s, 600)

    def test_bl232_t2_slow_polls_still_count(self):
        res, stops = _wait(_Clock([200, 200]), [RUNNING] * 4, 300)
        self.assertEqual((res.timed_out, stops), (True, 1))

    def test_bl232_t3_a_stopped_job_says_who_stopped_it(self):
        with temp_dir(prefix="pl-test-bl232-") as tmp:
            folder = jobs._jobs_dir(tmp)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "j1.json").write_text("{}", encoding="utf-8")
            (folder / "j1.pid").write_text("4\n", encoding="utf-8")
            with mock.patch.object(jobs, "pid_matches", return_value=False), mock.patch.object(
                jobs, "pid_alive", return_value=False
            ):
                self.assertEqual(jobs.state(tmp, "j1").detail, "no process")
                (folder / "j1.stopped").write_text("1\n", encoding="utf-8")
                self.assertEqual(jobs.state(tmp, "j1").detail, "stopped by pl")

    @needs_git
    def test_bl232_t4_a_judge_run_says_why_the_job_failed(self):
        cases = (
            (True, "", "RESULT: fail job DIED (timed out)"),
            (False, "no process", "RESULT: fail job DIED (no process)"),
            (False, "", "RESULT: fail job DIED"),
        )
        for timed_out, detail, line in cases:
            with temp_dir(prefix="pl-test-bl232-") as tmp:
                paths = _write_repo(tmp)
                result = RunResult("j1", "DIED", None, 1.0, timed_out, detail=detail)
                with mock.patch(
                    "packleader.agents.template.run_and_wait", return_value=result
                ), mock.patch("packleader.jobs.output", return_value=""):
                    code, out, err = _run_cli(
                        ["judge", "run", paths["doc"], "--source", paths["source"], "--root", paths["root"]]
                    )
                self.assertEqual(code, 1)
                self.assertIn(line, out.splitlines())

    @unittest.skipUnless(os.name == "nt", "needs PowerShell")
    def test_bl232_t5_a_batch_file_command_on_a_host_still_gets_an_exit_code(self):
        with temp_dir(prefix="pl-test-bl232-") as tmp, _FakeCwd(self):
            for number, (ending, job_id) in enumerate((("exit /b 3", "b232-a"), ("exit 3", "b232-b"))):
                tool = Path(tmp) / ("tool%d.cmd" % number)
                tool.write_bytes(("@echo off\r\necho got %*\r\n" + ending + "\r\n").encode("ascii"))
                pid = remote_win.start(FAKE_HOST, job_id, [str(tool), "two words", "a&b"], tmp)
                deadline = time.time() + 60.0
                current = remote_win.state(FAKE_HOST, job_id, pid)
                while current.name == "RUNNING" and time.time() < deadline:
                    time.sleep(0.5)
                    current = remote_win.state(FAKE_HOST, job_id, pid)
                self.assertEqual((current.name, current.rc), ("DONE", 3), ending)


if __name__ == "__main__":
    unittest.main()
