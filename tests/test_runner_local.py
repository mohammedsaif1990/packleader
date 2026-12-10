"""Local runner (B2 item A3, test T6)."""

import os
import sys
import time
import unittest
from pathlib import Path

from packleader.runners.local import LocalRunner
from tests.support import temp_dir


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
        with temp_dir(prefix="pl-test-runner-t6-") as tmp:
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


class B2T14QuotingBoundedTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows quoting")
    def test_b2_t14_windows_quoting_reject(self):
        with temp_dir(prefix="pl-test-b2t14w-") as tmp:
            amp_dir = Path(tmp) / "a&b"
            amp_dir.mkdir(parents=True, exist_ok=True)
            runner = LocalRunner(str(amp_dir))
            rc, output = runner.run_script("echo hello")
            self.assertEqual(rc, 0)
            self.assertIn("hello", output)

            pct_dir = Path(tmp) / "p%x"
            pct_dir.mkdir(parents=True, exist_ok=True)
            bad = LocalRunner(str(pct_dir))
            with self.assertRaises(ValueError):
                bad.run_script("echo hello")

    def test_b2_t14_bounded_collect_cleans_up(self):
        import subprocess
        from unittest import mock
        with temp_dir(prefix="pl-test-b2t14-") as tmp:
            runner = LocalRunner(tmp)
            scripts_dir = Path(tmp) / ".packleader" / "scripts"
            if os.name == "nt":
                slow = "ping -n 30 127.0.0.1 >nul"
            else:
                slow = "sleep 30"
            real_popen = subprocess.Popen
            real_communicate = real_popen.communicate
            created = []

            def _recording(cmd, **kwargs):
                proc = real_popen(cmd, **kwargs)
                if not (isinstance(cmd, list) and len(cmd) > 0 and cmd[0] == "taskkill"):
                    created.append(proc)
                return proc

            def _fake_communicate(self, *args, **kwargs):
                if self in created:
                    cmd = getattr(self, "args", None)
                    if not (isinstance(cmd, list) and len(cmd) > 0 and cmd[0] == "taskkill"):
                        raise subprocess.TimeoutExpired(cmd="slow", timeout=1)
                return real_communicate(self, *args, **kwargs)

            try:
                with mock.patch.object(
                    subprocess, "Popen", side_effect=_recording
                ):
                    with mock.patch.object(
                        real_popen, "communicate", _fake_communicate
                    ):
                        rc, _ = runner.run_script(slow, timeout_s=1)
            finally:
                for proc in created:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    except Exception:
                        pass
            self.assertEqual(rc, 124)
            self.assertEqual(list(scripts_dir.iterdir()), [])


class Bl22cRunnerTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows scripts dir")
    def test_bl22c_t1_scripts_dir_percent(self):
        from unittest import mock
        with temp_dir(prefix="pl-test-bl22c-t1-") as tmp:
            target = Path(tmp) / "p%x"
            target.mkdir(parents=True, exist_ok=True)
            runner = LocalRunner(tmp)
            with mock.patch.object(
                LocalRunner, "_scripts_dir", return_value=target
            ):
                with self.assertRaises(ValueError):
                    runner.run_script("echo hi")
            self.assertEqual(list(target.iterdir()), [])

    def test_bl22c_t2_timeout_fallback_no_close(self):
        import subprocess
        from unittest import mock
        from packleader.runners import local as local_mod
        with temp_dir(prefix="pl-test-bl22c-t2-") as tmp:
            runner = LocalRunner(tmp)
            fake_proc = mock.Mock()
            fake_proc.pid = 999999
            fake_proc.stdout = mock.Mock()
            fake_proc.communicate.side_effect = subprocess.TimeoutExpired(
                "x", 1
            )
            fake_proc.kill = mock.Mock()
            fake_proc.wait = mock.Mock()
            with mock.patch.object(
                local_mod.subprocess, "Popen", return_value=fake_proc
            ):
                with mock.patch.object(
                    local_mod.subprocess, "run",
                    return_value=mock.Mock(),
                ):
                    with mock.patch.object(
                        local_mod.os, "killpg", create=True
                    ):
                        rc, _ = runner.run_script("x", timeout_s=0.01)
            self.assertEqual(rc, 124)
            if os.name == "nt":
                fake_proc.stdout.close.assert_not_called()
                fake_proc.wait.assert_called_once_with(timeout=5)
            else:
                fake_proc.stdout.close.assert_called_once_with()

    @unittest.skipUnless(os.name == "nt", "Windows quoting")
    def test_bl22c_t3_amp_root_still_runs(self):
        with temp_dir(prefix="pl-test-bl22c-t3-") as tmp:
            root = Path(tmp) / "a&b"
            root.mkdir(parents=True, exist_ok=True)
            runner = LocalRunner(str(root))
            rc, output = runner.run_script("echo hello")
            self.assertEqual(rc, 0)
            self.assertIn("hello", output)


if __name__ == "__main__":
    unittest.main()
