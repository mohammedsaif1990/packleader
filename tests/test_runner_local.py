"""Local runner (B2 item A3, test T6)."""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from packleader.runners.local import LocalRunner


def _wait_state(runner, job_id, names, timeout=20.0):
    deadline = time.time() + timeout
    current = None
    while True:
        current = runner.job_state(job_id)
        if current.name in names:
            return current
        if time.time() >= deadline:
            raise AssertionError(
                "timed out waiting for %s, last=%r" % (names, current)
            )
        time.sleep(0.1)


class RunScriptTest(unittest.TestCase):
    def test_b2_t6_run_script_and_jobs(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-runner-t6-") as tmp:
            runner = LocalRunner(tmp)
            scripts_dir = Path(tmp) / ".packleader" / "scripts"

            rc, output = runner.run_script("echo hello")
            self.assertEqual(rc, 0)
            self.assertIn("hello", output)
            self.assertEqual(list(scripts_dir.iterdir()), [])

            if os.name == "nt":
                rc, _ = runner.run_script("exit /b 5")
            else:
                rc, _ = runner.run_script("exit 5")
            self.assertEqual(rc, 5)
            self.assertEqual(list(scripts_dir.iterdir()), [])

            if os.name == "nt":
                slow = "ping -n 30 127.0.0.1 >nul"
            else:
                slow = "sleep 30"
            started = time.time()
            rc, _ = runner.run_script(slow, timeout_s=1)
            elapsed = time.time() - started
            self.assertEqual(rc, 124)
            self.assertLess(elapsed, 20.0)
            self.assertEqual(list(scripts_dir.iterdir()), [])

            job_id = runner.start_job(
                [sys.executable, "-c", "print('from-job')"], tag="t6job"
            )
            current = _wait_state(runner, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)


if __name__ == "__main__":
    unittest.main()
