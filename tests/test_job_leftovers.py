"""BL-35 leftover-process cleanup tests (T1-T4)."""

import os
import sys
import time
import unittest
from unittest import mock

from packleader import jobs
from tests.support import temp_dir


def _wait_state(root, job_id, want, timeout=20.0):
    deadline = time.time() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name == want:
            return current
        if time.time() >= deadline:
            raise AssertionError(
                "job %s state %s, wanted %s after %s s"
                % (job_id, current.name, want, timeout)
            )
        time.sleep(0.1)


@unittest.skipUnless(os.name == "posix", "needs sh")
class Bl35PosixLeftoversTest(unittest.TestCase):
    def test_bl35_t1_posix_kills_leftover_group(self):
        with temp_dir() as root:
            marker = os.path.join(root, "child.pid")
            job_id = jobs.start(
                root,
                ["sh", "-c", "sleep 300 & echo $! > '%s'" % marker],
                tag="bl35",
            )
            _wait_state(root, job_id, "DONE")
            child_pid = None
            deadline = time.time() + 5.0
            while child_pid is None and time.time() < deadline:
                try:
                    with open(marker, encoding="utf-8") as handle:
                        child_pid = int(handle.read().strip().split()[0])
                except (OSError, ValueError, IndexError):
                    time.sleep(0.1)
            self.assertIsNotNone(child_pid)
            os.kill(child_pid, 0)
            self.assertTrue(jobs.kill_leftovers(root, job_id))
            try:
                deadline = time.monotonic() + 5.0
                gone = False
                while time.monotonic() < deadline:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        gone = True
                        break
                    except OSError:
                        pass
                    try:
                        with open(
                            "/proc/%d/stat" % child_pid, encoding="utf-8"
                        ) as handle:
                            stat_text = handle.read()
                        if stat_text.rsplit(")", 1)[1].split()[0] == "Z":
                            gone = True
                            break
                    except (OSError, IndexError):
                        pass
                    time.sleep(0.1)
                self.assertTrue(
                    gone, "leftover child %d still alive" % child_pid
                )
            finally:
                try:
                    os.kill(child_pid, 9)
                except OSError:
                    pass


class Bl35KillLeftoversGuardTest(unittest.TestCase):
    def test_bl35_t2_running_and_clean_return_false(self):
        with temp_dir() as root:
            running_id = jobs.start(
                root,
                [sys.executable, "-c", "import time; time.sleep(60)"],
                tag="bl35",
            )
            try:
                _wait_state(root, running_id, "RUNNING")
                self.assertFalse(jobs.kill_leftovers(root, running_id))
                self.assertEqual(
                    jobs.state(root, running_id).name, "RUNNING"
                )
            finally:
                jobs.stop(root, running_id)
            done_id = jobs.start(
                root, [sys.executable, "-c", "pass"], tag="bl35"
            )
            _wait_state(root, done_id, "DONE")
            with mock.patch.object(
                jobs, "_win_proc_table", return_value=[]
            ):
                self.assertFalse(jobs.kill_leftovers(root, done_id))
            self.assertFalse(jobs.kill_leftovers(root, "no-such-job"))


class Bl35DescendantsTest(unittest.TestCase):
    def test_bl35_t3_descendants(self):
        table = [
            (10, 1, 100.0),
            (11, 10, 101.0),
            (12, 11, 102.0),
            (13, 1, 103.0),
            (14, 10, 50.0),
        ]
        self.assertEqual(jobs._descendants(table, 10, 100.0), [11, 12])
        self.assertEqual(
            jobs._descendants(table, 10, 0.0), [11, 12, 14]
        )
        self.assertEqual(jobs._descendants(table, 99, 0.0), [])
        self.assertEqual(
            jobs._descendants([(1, 2, 5.0), (2, 1, 5.0)], 1, 0.0), [2]
        )


class Bl35WinTableTest(unittest.TestCase):
    def test_bl35_t4_win_table_parse(self):
        seen = []

        def fake_run(argv, **kwargs):
            seen.append((argv, kwargs))
            result = mock.Mock()
            result.returncode = 0
            result.stdout = "10 1 100.5\ngarbage\n11 10 101\n\n"
            return result

        with mock.patch.object(jobs.subprocess, "run", fake_run):
            table = jobs._win_proc_table()
        self.assertEqual(table, [(10, 1, 100.5), (11, 10, 101.0)])
        self.assertTrue(seen)
        self.assertEqual(seen[0][0][0], "powershell")

        def fake_fail(argv, **kwargs):
            result = mock.Mock()
            result.returncode = 1
            result.stdout = "10 1 100.5\n"
            return result

        with mock.patch.object(jobs.subprocess, "run", fake_fail):
            self.assertEqual(jobs._win_proc_table(), [])


if __name__ == "__main__":
    unittest.main()
