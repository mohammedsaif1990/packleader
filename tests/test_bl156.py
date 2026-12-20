"""BL-156 retry of the remote commit's scp copy after a transient failure."""

import contextlib
import io
import types
import unittest
from unittest import mock

from packleader import remote_git
from tests.support import temp_dir


def _host():
    return types.SimpleNamespace(ssh="box", os="linux")


def _scp_fake(results):
    calls = []

    def _fake(argv):
        calls.append(list(argv))
        return results[min(len(calls) - 1, len(results) - 1)]

    _fake.calls = calls
    return _fake


class Bl156Test(unittest.TestCase):
    def test_bl156_t1_retry_then_ok(self):
        host = _host()
        fake = _scp_fake([(1, "Connection closed"), (0, "")])
        err_buf = io.StringIO()
        with mock.patch.object(
            remote_git, "mkdir", return_value=("", None)
        ), mock.patch.object(
            remote_git, "_scp", side_effect=fake
        ), mock.patch.object(
            remote_git.time, "sleep"
        ) as sleep_mock, contextlib.redirect_stderr(err_buf):
            result = remote_git.upload(host, "local.txt", "box:/srv/msg.txt")
        self.assertIsNone(result)
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(fake.calls[0], fake.calls[1])
        sleep_mock.assert_called_once_with(remote_git.UPLOAD_RETRY_WAIT_S)
        self.assertIn(
            "NOTE scp to box failed (Connection closed);"
            " trying once more in 5 s",
            err_buf.getvalue(),
        )

    def test_bl156_t2_both_fail_returns_second(self):
        host = _host()
        fake = _scp_fake([(1, "reset"), (1, "")])
        err_buf = io.StringIO()
        with mock.patch.object(
            remote_git, "mkdir", return_value=("", None)
        ), mock.patch.object(
            remote_git, "_scp", side_effect=fake
        ), mock.patch.object(
            remote_git.time, "sleep"
        ), contextlib.redirect_stderr(err_buf):
            result = remote_git.upload(host, "local.txt", "box:/srv/msg.txt")
        self.assertEqual(result, "scp exited 1")
        self.assertEqual(len(fake.calls), 2)

    def test_bl156_t3_clean_copy_no_retry(self):
        host = _host()
        fake = _scp_fake([(0, "")])
        err_buf = io.StringIO()
        with mock.patch.object(
            remote_git, "mkdir", return_value=("", None)
        ), mock.patch.object(
            remote_git, "_scp", side_effect=fake
        ), mock.patch.object(
            remote_git.time, "sleep"
        ) as sleep_mock, contextlib.redirect_stderr(err_buf):
            result = remote_git.upload(host, "local.txt", "box:/srv/msg.txt")
        self.assertIsNone(result)
        self.assertEqual(len(fake.calls), 1)
        sleep_mock.assert_not_called()
        self.assertEqual(err_buf.getvalue(), "")

    def test_bl156_t4_mkdir_fail_no_scp(self):
        host = _host()
        fake = _scp_fake([(0, "")])
        with mock.patch.object(
            remote_git, "mkdir", return_value=(None, "mk")
        ), mock.patch.object(
            remote_git, "_scp", side_effect=fake
        ), mock.patch.object(
            remote_git.time, "sleep"
        ) as sleep_mock:
            result = remote_git.upload(host, "local.txt", "box:/srv/msg.txt")
        self.assertEqual(result, "mk")
        self.assertEqual(fake.calls, [])
        sleep_mock.assert_not_called()

    def test_bl156_t5_commit_notes_nothing_committed(self):
        from tests.test_remote_commit import (
            FP,
            _remote_round,
            _RunGitFake,
            _run_commit,
        )

        with temp_dir(prefix="pl-test-bl156-t5-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake()
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake,
                upload_err="scp exited 1",
            )
        self.assertEqual(code, 1)
        note = (
            "NOTE nothing was committed;"
            " run pl commit again when the host answers"
        )
        self.assertIn(note, out)
        self.assertLess(out.index(note), out.index("commit: fail"))

    def test_bl156_t6_t8_scp_failure_passes(self):
        from tests.test_remote_worktree import (
            T8ScpFailureTest,
        )

        T8ScpFailureTest("test_bl75a_t8_scp_failure").test_bl75a_t8_scp_failure()


if __name__ == "__main__":
    unittest.main()
