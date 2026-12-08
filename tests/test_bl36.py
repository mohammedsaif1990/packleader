"""BL-36 round 1 tests: no console window flags plus remote state race (T1-T3)."""

import os
import sys
import time
import unittest
from unittest import mock

from packleader import jobs
from packleader import remote_win
from tests.support import temp_dir


def _wait_state(root, job_id, timeout=20.0):
    deadline = time.time() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name != "RUNNING":
            return current
        if time.time() >= deadline:
            raise AssertionError("job %s still RUNNING" % job_id)
        time.sleep(0.1)


class Bl36Test(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows creationflags")
    def test_bl36_t1_no_window_flags(self):
        with temp_dir(prefix="pl-test-bl36-t1-") as tmp:
            real_popen = jobs.subprocess.Popen
            seen = []

            def _capture(cmd, **kwargs):
                seen.append(dict(kwargs))
                return real_popen(cmd, **kwargs)

            with mock.patch.object(
                jobs.subprocess, "Popen", side_effect=_capture
            ):
                job_id = jobs.start(
                    tmp,
                    [sys.executable, "-c", "print('hi')"],
                    tag="bl36t1",
                )
            current = _wait_state(tmp, job_id)
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            self.assertGreaterEqual(len(seen), 1)
            flags = seen[0].get("creationflags", 0)
            self.assertNotEqual(flags & 0x08000000, 0)
            self.assertEqual(flags & 0x00000008, 0)

    def test_bl36_t2_startup_object(self):
        recorded = []

        def _fake_run_ps(alias, text, host_dir=None):
            recorded.append(text)
            self.assertIsNone(host_dir)
            return "PID=4242"

        with mock.patch.object(remote_win, "run_ps", side_effect=_fake_run_ps):
            pid = remote_win.start("h", "j1", ["x"], None)
        self.assertEqual(pid, 4242)
        self.assertEqual(len(recorded), 1)
        script = recorded[0]
        self.assertIn("Win32_ProcessStartup", script)
        self.assertIn("ShowWindow", script)
        self.assertNotIn("CreateFlags", script)
        self.assertIn("ProcessStartupInformation", script)

    def test_bl36_t3_state_order(self):
        recorded = []

        def _fake_run_ps(alias, text, host_dir=None):
            recorded.append(text)
            self.assertIsNone(host_dir)
            return "STATE 1 0 0"

        with mock.patch.object(remote_win, "run_ps", side_effect=_fake_run_ps):
            current = remote_win.state("h", "j1", 7)
        self.assertEqual(current.name, "DONE")
        self.assertEqual(current.rc, 0)
        self.assertEqual(len(recorded), 1)
        script = recorded[0]
        self.assertLess(
            script.index("Get-Process -Id 7"), script.index(".done")
        )


if __name__ == "__main__":
    unittest.main()
