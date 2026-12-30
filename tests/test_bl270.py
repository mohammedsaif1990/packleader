"""BL-270: a host job whose process number went to another program is not running and is never stopped."""

import os
import sys
import unittest
from unittest import mock

from packleader import jobs
from packleader import remote_posix
from packleader import remote_win
from tests.support import temp_dir
from tests.test_bl173 import _mk_host
from tests.test_remote_win import FAKE_HOST
from tests.test_remote_win import _FakeCwd

REUSED = jobs.JobState("DIED", None, "pid reused")
RUNNING = jobs.JobState("RUNNING", None, "")


class ReusedPidTest(unittest.TestCase):
    def test_bl270_t1_only_the_job_of_the_process_runs(self):
        runner = remote_win if os.name == "nt" else remote_posix
        with _FakeCwd(self):
            argv = [sys.executable, "-c", "import time; time.sleep(60)"]
            pid = runner.start(FAKE_HOST, "j1-own", argv, None)
            try:
                found = runner.states(FAKE_HOST, [("j1-own", pid), ("j2-old", pid)])
                self.assertEqual(found, {"j1-own": RUNNING, "j2-old": REUSED})
                self.assertEqual(runner.state(FAKE_HOST, "j1-own", pid), RUNNING)
                self.assertEqual(runner.state(FAKE_HOST, "j2-old", pid), REUSED)
            finally:
                runner.stop(FAKE_HOST, "j1-own", pid)

    def test_bl270_t2_stop_leaves_the_other_program_alone(self):
        runner = remote_win if os.name == "nt" else remote_posix
        with _FakeCwd(self) as login:
            os.makedirs(os.path.join(login, ".packleader", "jobs"))
            with temp_dir() as root:
                _mk_host(root, "j3-old", os.getpid(), host=FAKE_HOST)
                with mock.patch.object(jobs, "_host_runner", return_value=runner):
                    with mock.patch.object(runner, "stop") as stopped:
                        self.assertFalse(jobs.stop(root, "j3-old"))
                stopped.assert_not_called()

    def test_bl270_t3_the_id_in_the_answer_decides(self):
        text = "LIVE 5\nLIVE 6 j2\nLIVE 7 ?\nLIVE 8 other\nEND\n"
        pairs = [("j1", 5), ("j2", 6), ("j3", 7), ("j4", 8), ("j5", 9)]
        found = remote_win.read_states("far", text, pairs)
        gone = jobs.JobState("DIED", None, "no process")
        self.assertEqual(found, {"j1": RUNNING, "j2": RUNNING, "j3": REUSED, "j4": REUSED, "j5": gone})


if __name__ == "__main__":
    unittest.main()
