"""Connect retry tests for BL-139c."""

import subprocess
import unittest
from unittest import mock

from packleader import remote_win
from packleader.jobs import JobError


class ConnectRetryTest(unittest.TestCase):
    TIMEOUT = "ssh: connect to host box port 22: Connection timed out\n"

    def _run_with(self, replies, **kwargs):
        calls = []
        pending = list(replies)

        def _fake(*args, **kw):
            calls.append((args, kw))
            return pending.pop(0)

        with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
            with mock.patch.object(remote_win.time, "sleep") as sleep:
                try:
                    out = remote_win._run("box", ["ssh", "box", "x"], **kwargs)
                except JobError as exc:
                    return ("error", str(exc), calls, sleep)
                return ("ok", out, calls, sleep)

    def test_t1_retry_then_success(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(a, 255, "", self.TIMEOUT),
            subprocess.CompletedProcess(a, 0, "hello\n", ""),
        ]
        status, out, calls, sleep = self._run_with(replies)
        self.assertEqual(status, "ok")
        self.assertEqual(out, "hello")
        self.assertEqual(len(calls), 2)
        sleep.assert_called_once_with(5)

    def test_t2_gives_up_after_five_tries(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(a, 255, "", self.TIMEOUT),
            subprocess.CompletedProcess(a, 255, "", self.TIMEOUT),
            subprocess.CompletedProcess(a, 255, "", self.TIMEOUT),
            subprocess.CompletedProcess(a, 255, "", self.TIMEOUT),
            subprocess.CompletedProcess(a, 255, "", self.TIMEOUT),
        ]
        status, out, calls, sleep = self._run_with(replies)
        self.assertEqual(status, "error")
        self.assertEqual(
            out,
            "ssh box: ssh: connect to host box port 22: Connection timed out"
            " (could not connect in 5 tries; nothing ran on the host)",
        )
        self.assertEqual(len(calls), 5)
        self.assertEqual(
            [c.args[0] for c in sleep.call_args_list], [5, 10, 30, 60]
        )

    def test_t3_unresolvable_host_retried(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(
                a, 255, "", "ssh: Could not resolve hostname box:"
                " Name or service not known\n"
            ),
            subprocess.CompletedProcess(a, 0, "ok\n", ""),
        ]
        status, out, calls, sleep = self._run_with(replies)
        self.assertEqual(status, "ok")
        self.assertEqual(out, "ok")
        self.assertEqual(len(calls), 2)

    def test_t4_other_ssh_error_not_retried(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(
                a, 255, "", "Permission denied (publickey).\n"
            ),
        ]
        status, out, calls, sleep = self._run_with(replies)
        self.assertEqual(status, "error")
        self.assertEqual(out, "ssh box: Permission denied (publickey).")
        self.assertEqual(len(calls), 1)
        sleep.assert_not_called()

    def test_t5_non_255_not_retried(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(a, 1, "", self.TIMEOUT),
        ]
        status, out, calls, sleep = self._run_with(replies)
        self.assertEqual(status, "error")
        self.assertEqual(
            out,
            "ssh box: ssh: connect to host box port 22: Connection timed out",
        )
        self.assertEqual(len(calls), 1)
        sleep.assert_not_called()

    def test_t6_input_bytes_retried(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(a, 255, b"", self.TIMEOUT.encode()),
            subprocess.CompletedProcess(a, 0, b"ok\n", b""),
        ]
        status, out, calls, sleep = self._run_with(replies, input="data\n")
        self.assertEqual(status, "ok")
        self.assertEqual(out, "ok")
        self.assertEqual(len(calls), 2)
        for args, kw in calls:
            self.assertEqual(kw.get("input"), b"data\n")


if __name__ == "__main__":
    unittest.main()
