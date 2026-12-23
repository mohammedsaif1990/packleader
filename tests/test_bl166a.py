"""Lost connection retry tests for BL-166a."""

import subprocess
import unittest
from unittest import mock

from packleader import remote_git
from packleader import remote_posix
from packleader import remote_win
from packleader import verify_remote
from packleader.jobs import JobError
from packleader.jobs import JobState
from packleader.product import Host


def _host():
    return Host(
        name="box",
        ssh="box",
        os="linux",
        shell="posix",
        work_root="/srv",
        live_paths=(),
    )


class T1RefusedLoginTest(unittest.TestCase):
    def test_bl166a_t1_refused_then_ok(self):
        a = ["ssh", "box", "x"]
        err = (
            "kex_exchange_identification: read: Connection reset by peer\n"
            "Connection reset by 10.0.0.5 port 22\n"
        )
        replies = [
            subprocess.CompletedProcess(a, 255, "", err),
            subprocess.CompletedProcess(a, 0, "ok\n", ""),
        ]
        calls = []
        pending = list(replies)
        with mock.patch.object(remote_win.time, "sleep") as sleep:
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                out = remote_win._run("box", ["ssh", "box", "x"])
        self.assertEqual(out, "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [5])

    def test_bl166a_t1_bare_reset_is_lost(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(
                a, 255, "", "Connection reset by 10.0.0.5 port 22\n"
            ),
        ]
        calls = []
        pending = list(replies)
        with mock.patch.object(remote_win.time, "sleep"):
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                with self.assertRaises(remote_win.LostConnection):
                    remote_win._run("box", ["ssh", "box", "x"])
        self.assertEqual(len(calls), 1)


class T2LostStateTest(unittest.TestCase):
    def test_bl166a_t2_lost_once(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(
                a, 255, "", "Read from remote host box: Connection reset by peer\n"
            ),
        ]
        calls = []
        pending = list(replies)
        with mock.patch.object(remote_win.time, "sleep"):
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                with self.assertRaises(remote_win.LostConnection) as ctx:
                    remote_win._run("box", ["ssh", "box", "x"])
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            str(ctx.exception).endswith("the command may have run on the host)")
        )

    def test_bl166a_t2_state_retries(self):
        a = ["ssh", "box", "x"]
        win_replies = [
            subprocess.CompletedProcess(
                a, 255, "", "Read from remote host box: Connection reset by peer\n"
            ),
            subprocess.CompletedProcess(a, 0, "STATE 1 0 0\n", ""),
        ]
        calls = []
        pending = list(win_replies)
        with mock.patch.object(remote_win.time, "sleep"):
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                st = remote_win.state("box", "j1", 5)
        self.assertEqual(st.name, "DONE")
        self.assertEqual(st.rc, 0)
        self.assertEqual(len(calls), 2)

    def test_bl166a_t2_posix_state_retries(self):
        a = ["ssh", "box", "x"]
        err = "Read from remote host box: Connection reset by peer\n".encode()
        posix_replies = [
            subprocess.CompletedProcess(a, 255, b"", err),
            subprocess.CompletedProcess(a, 0, b"STATE 1 0 0\n", b""),
        ]
        calls = []
        pending = list(posix_replies)
        with mock.patch.object(remote_win.time, "sleep"):
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                st = remote_posix.state("box", "j1", 5)
        self.assertEqual(st.name, "DONE")
        self.assertEqual(st.rc, 0)
        self.assertEqual(len(calls), 2)

    def test_bl166a_t2_start_no_retry(self):
        a = ["ssh", "box", "x"]
        replies = [
            subprocess.CompletedProcess(
                a, 255, "", "Read from remote host box: Connection reset by peer\n"
            ),
        ]
        calls = []
        pending = list(replies)
        with mock.patch.object(remote_win.time, "sleep"):
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                with self.assertRaises(remote_win.LostConnection):
                    remote_win.start("box", "j1", ["x"], None)
        self.assertEqual(len(calls), 1)


class T3FetchTest(unittest.TestCase):
    def _fetch_with(self, replies):
        calls = []
        pending = list(replies)
        with mock.patch.object(remote_win.time, "sleep") as sleep:
            def _fake(*args, **kw):
                calls.append((args, kw))
                return pending.pop(0)
            with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
                try:
                    remote_win.fetch("box", "j1.out", "local")
                except JobError as exc:
                    return ("error", exc, calls, sleep)
                return ("ok", None, calls, sleep)

    def test_bl166a_t3_fetch_retry_ok(self):
        a = ["scp", "box:x", "local"]
        replies = [
            subprocess.CompletedProcess(a, 255, "", "scp: Connection closed\n"),
            subprocess.CompletedProcess(a, 0, "", ""),
        ]
        status, _exc, calls, _sleep = self._fetch_with(replies)
        self.assertEqual(status, "ok")
        self.assertEqual(len(calls), 2)

    def test_bl166a_t3_fetch_gives_up(self):
        a = ["scp", "box:x", "local"]
        replies = [
            subprocess.CompletedProcess(a, 255, "", "scp: Connection closed\n"),
            subprocess.CompletedProcess(a, 255, "", "scp: Connection closed\n"),
            subprocess.CompletedProcess(a, 255, "", "scp: Connection closed\n"),
            subprocess.CompletedProcess(a, 255, "", "scp: Connection closed\n"),
        ]
        status, exc, calls, sleep = self._fetch_with(replies)
        self.assertEqual(status, "error")
        self.assertIsInstance(exc, remote_win.LostConnection)
        self.assertEqual(len(calls), 4)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 5, 15])

    def test_bl166a_t3_fetch_old_scp(self):
        a = ["scp", "box:x", "local"]
        replies = [
            subprocess.CompletedProcess(a, 1, "", "lost connection\n"),
            subprocess.CompletedProcess(a, 0, "", ""),
        ]
        status, _exc, calls, _sleep = self._fetch_with(replies)
        self.assertEqual(status, "ok")
        self.assertEqual(len(calls), 2)

    def test_bl166a_t3_fetch_missing_not_retried(self):
        a = ["scp", "box:x", "local"]
        replies = [
            subprocess.CompletedProcess(
                a, 1, "", "scp: x: No such file or directory\n"
            ),
        ]
        status, exc, calls, sleep = self._fetch_with(replies)
        self.assertEqual(status, "error")
        self.assertNotIsInstance(exc, remote_win.LostConnection)
        self.assertIsInstance(exc, JobError)
        self.assertEqual(len(calls), 1)
        sleep.assert_not_called()


class T4RepeatableTest(unittest.TestCase):
    def test_bl166a_t4_run_git_repeatable(self):
        host = _host()
        calls = []

        def _fake(h, text):
            calls.append(text)
            if len(calls) == 1:
                raise remote_win.LostConnection("ssh box: gone")
            return "x\n__PL_RC=0"

        with mock.patch.object(remote_win.time, "sleep"):
            with mock.patch.object(remote_git, "_remote", side_effect=_fake):
                out = remote_git.run_git(host, "/r", "-c", "a=b", "diff", "HEAD")
        self.assertEqual(out, ("x", ""))
        self.assertEqual(len(calls), 2)

    def test_bl166a_t4_run_git_not_repeatable(self):
        host = _host()
        calls = []

        def _fake(h, text):
            calls.append(text)
            raise remote_win.LostConnection("ssh box: gone")

        with mock.patch.object(remote_win.time, "sleep"):
            with mock.patch.object(remote_git, "_remote", side_effect=_fake):
                out = remote_git.run_git(host, "/r", "commit", "-m", "m")
        self.assertEqual(out, (None, "ssh box: gone"))
        self.assertEqual(len(calls), 1)

    def test_bl166a_t4_repeatable_words(self):
        with mock.patch.object(remote_win.time, "sleep"):
            self.assertTrue(
                remote_git._repeatable(["worktree", "list", "--porcelain"])
            )
            self.assertFalse(remote_git._repeatable(["worktree", "add", "x"]))
            self.assertFalse(remote_git._repeatable(["push"]))
            self.assertFalse(remote_git._repeatable([]))


class T5FingerprintReasonTest(unittest.TestCase):
    def test_bl166a_t5_collect_names_reason(self):
        host = _host()

        def _fake(h, text):
            raise JobError("ssh box: Connection refused")

        with mock.patch.object(remote_win.time, "sleep"):
            with mock.patch.object(remote_git, "_remote", side_effect=_fake):
                tree, _num, _uni, why_msg = verify_remote.collect(host, "/w", "abc")
                fp = remote_git.tree_fingerprint(host, "/w")
        self.assertIsNone(tree)
        self.assertEqual(
            why_msg, "cannot fingerprint remote worktree /w: ssh box: Connection refused"
        )
        self.assertIsNone(fp)


class T6RedRunLostTest(unittest.TestCase):
    def test_bl166a_t6_red_run_recovers(self):
        host = _host()
        clock = [0.0]

        def _fake_clock():
            return clock[0]

        def _fake_sleep(s):
            clock[0] += s

        states = [
            JobError("ssh box: x"),
            JobError("ssh box: x"),
            JobState("DONE", 1, ""),
        ]

        def _fake_state(_root, _job_id):
            nxt = states.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        with mock.patch.object(remote_win.time, "sleep"):
            with mock.patch.object(
                remote_git, "_remote", return_value="__PL_RC=0"
            ):
                with mock.patch.object(
                    verify_remote.jobs, "start", return_value="j1"
                ):
                    with mock.patch.object(
                        verify_remote.jobs, "state", side_effect=_fake_state
                    ):
                        with mock.patch.object(
                            verify_remote.jobs, "output", return_value="boom"
                        ):
                            res = verify_remote.red_run(
                                "root",
                                host,
                                "/w",
                                "0" * 40,
                                1,
                                "a" * 40,
                                ["tests/test_x.py"],
                                ["echo", "hi"],
                                5000,
                                clock=_fake_clock,
                                sleep=_fake_sleep,
                                poll_s=1.0,
                            )
        self.assertEqual(res, (1, b"boom", False))

    def test_bl166a_t6_red_run_gives_up(self):
        host = _host()
        clock = [0.0]

        def _fake_clock():
            return clock[0]

        def _fake_sleep(s):
            clock[0] += s

        def _always(_root, _job_id):
            raise JobError("ssh box: x")

        with mock.patch.object(remote_win.time, "sleep"):
            with mock.patch.object(
                remote_git, "_remote", return_value="__PL_RC=0"
            ):
                with mock.patch.object(
                    verify_remote.jobs, "start", return_value="j1"
                ):
                    with mock.patch.object(
                        verify_remote.jobs, "state", side_effect=_always
                    ):
                        with mock.patch.object(
                            verify_remote.jobs, "output", return_value="boom"
                        ):
                            with self.assertRaises(verify_remote.VerifyRemoteError) as ctx:
                                verify_remote.red_run(
                                    "root",
                                    host,
                                    "/w",
                                    "0" * 40,
                                    1,
                                    "a" * 40,
                                    ["tests/test_x.py"],
                                    ["echo", "hi"],
                                    5000,
                                    clock=_fake_clock,
                                    sleep=_fake_sleep,
                                    poll_s=100,
                                )
        self.assertIn("ssh box: x; job j1 may still run on the host", str(ctx.exception))
        self.assertEqual(clock[0], 900)


if __name__ == "__main__":
    unittest.main()
