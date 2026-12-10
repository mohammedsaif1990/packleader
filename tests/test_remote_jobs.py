"""Remote host job tests through the fake host (B6a-1b, T1-T8)."""

import glob
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout

from packleader import cli
from packleader import jobs
from packleader import remote_win
from tests.support import temp_dir
from tests.test_remote_win import _FakeCwd, FAKE_HOST


def _wait_state(root, job_id, timeout=60.0):
    deadline = time.time() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name != "RUNNING":
            return current
        if time.time() >= deadline:
            raise AssertionError("job %s still RUNNING after %s s" % (job_id, timeout))
        time.sleep(0.5)


@unittest.skipUnless(os.name == "nt", "needs PowerShell")
class RemoteJobsTest(unittest.TestCase):
    def test_b6a1b_t1_start_state_cmd(self):
        with _FakeCwd(self) as login:
            pid = remote_win.start(
                FAKE_HOST, "b6a1b-x", [sys.executable, "-c", "print('hi')"], None
            )
            self.assertIsInstance(pid, int)
            self.assertGreater(pid, 0)
            deadline = time.time() + 60.0
            current = remote_win.state(FAKE_HOST, "b6a1b-x", pid)
            while current.name == "RUNNING":
                if time.time() >= deadline:
                    self.fail("remote job still RUNNING after 60 s")
                time.sleep(0.5)
                current = remote_win.state(FAKE_HOST, "b6a1b-x", pid)
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            with open(
                os.path.join(login, ".packleader", "jobs", "b6a1b-x.cmd"), "rb"
            ) as handle:
                raw = handle.read()
            self.assertTrue(raw.startswith(b"@echo off"))
            self.assertIn(b"\r\n", raw)
            raw.decode("ascii")

    def test_b6a1b_t2_host_start_output_json(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                with temp_dir() as cwd:
                    job_id = jobs.start(
                        root,
                        [sys.executable, "-c", "print('hi')"],
                        tag="b6a1",
                        host=FAKE_HOST,
                        cwd=cwd,
                    )
                    current = _wait_state(root, job_id)
                    self.assertEqual(current.name, "DONE")
                    self.assertEqual(current.rc, 0)
                    self.assertIn("hi", jobs.output(root, job_id))
                    with open(
                        os.path.join(root, ".packleader", "jobs", job_id + ".json"),
                        encoding="utf-8",
                    ) as handle:
                        data = json.load(handle)
                    self.assertEqual(data.get("host"), FAKE_HOST)
                    with open(
                        os.path.join(root, ".packleader", "jobs", job_id + ".pid"),
                        encoding="utf-8",
                    ) as handle:
                        pid_text = handle.read().strip()
                    self.assertGreater(int(pid_text), 0)

    def test_b6a1b_t3_nonzero_exit_wait_failed(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "import sys; sys.exit(3)"],
                    tag="b6a1",
                    host=FAKE_HOST,
                )
                current = _wait_state(root, job_id)
                self.assertEqual(current.name, "DONE")
                self.assertEqual(current.rc, 3)
                rc = cli.main(["wait", job_id, "--root", root, "--poll", "0.5"])
                self.assertEqual(rc, 1)

    def test_b6a1b_t4_stop_running_then_finished(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "import time; time.sleep(60)"],
                    tag="b6a1",
                    host=FAKE_HOST,
                )
                deadline = time.time() + 60.0
                while jobs.state(root, job_id).name != "RUNNING":
                    if time.time() >= deadline:
                        self.fail("remote job never reached RUNNING")
                    time.sleep(0.5)
                self.assertTrue(jobs.stop(root, job_id))
                deadline = time.time() + 10.0
                current = jobs.state(root, job_id)
                while current.name == "RUNNING":
                    if time.time() >= deadline:
                        self.fail("remote job still RUNNING after stop")
                    time.sleep(0.5)
                    current = jobs.state(root, job_id)
                self.assertEqual(current.name, "DIED")
                self.assertFalse(jobs.stop(root, job_id))

    def test_b6a1b_t5_chars_percent_quote(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "print('100%')"],
                    tag="b6a1",
                    host=FAKE_HOST,
                )
                current = _wait_state(root, job_id)
                self.assertEqual((current.name, current.rc), ("DONE", 0))
                self.assertIn("100%", jobs.output(root, job_id))
            with temp_dir() as root_err:
                with self.assertRaises(jobs.JobError) as ctx:
                    jobs.start(
                        root_err, ["cmd", "/c", 'echo a"b'], tag="b6a1", host=FAKE_HOST
                    )
                self.assertIn('"', str(ctx.exception))
                self.assertEqual(
                    glob.glob(os.path.join(root_err, ".packleader", "jobs", "*.json")),
                    [],
                )
                with self.assertRaises(jobs.JobError) as ctx2:
                    jobs.start(
                        root_err,
                        [sys.executable, "-c", "print(1)"],
                        tag="b6a1",
                        host=FAKE_HOST,
                        cwd='a"b',
                    )
                self.assertIn('"', str(ctx2.exception))
                self.assertEqual(
                    glob.glob(os.path.join(root_err, ".packleader", "jobs", "*.json")),
                    [],
                )
            with temp_dir() as root2:
                with temp_dir() as base:
                    credo = os.path.join(base, "o'k$x")
                    os.makedirs(credo)
                    job_id2 = jobs.start(
                        root2,
                        [sys.executable, "-c", "print('it''s')"],
                        tag="b6a1",
                        host=FAKE_HOST,
                        cwd=credo,
                    )
                    current2 = _wait_state(root2, job_id2)
                    self.assertEqual((current2.name, current2.rc), ("DONE", 0))
                    self.assertIn("its", jobs.output(root2, job_id2))

    def test_b6a2c_t1_metachars_plain_text(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "print('a&b|c^d<e>f!g(h)')"],
                    tag="b6a2c",
                    host=FAKE_HOST,
                )
                current = _wait_state(root, job_id)
                self.assertEqual((current.name, current.rc), ("DONE", 0))
                self.assertIn("a&b|c^d<e>f!g(h)", jobs.output(root, job_id))

    def test_b6a2c_t2_empty_space_backslash_args(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [
                        sys.executable,
                        "-c",
                        "import sys; print(sys.argv[1:])",
                        "x&y",
                        "",
                        "p q\\",
                        "plain",
                    ],
                    tag="b6a2c",
                    host=FAKE_HOST,
                )
                current = _wait_state(root, job_id)
                self.assertEqual((current.name, current.rc), ("DONE", 0))
                self.assertIn(
                    "['x&y', '', 'p q\\\\', 'plain']", jobs.output(root, job_id)
                )

    def test_b6a1b_t6_env_rejected_cli_host(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                with self.assertRaises(jobs.JobError) as ctx:
                    jobs.start(
                        root,
                        [sys.executable, "-c", "print(1)"],
                        tag="b6a1",
                        host=FAKE_HOST,
                        env={"A": "1"},
                    )
                self.assertEqual(
                    str(ctx.exception), "env is not supported for host jobs"
                )
            with temp_dir() as root2:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(
                        [
                            "job",
                            "start",
                            "--root",
                            root2,
                            "--host",
                            FAKE_HOST,
                            "--",
                            sys.executable,
                            "-c",
                            "print(1)",
                        ]
                    )
                self.assertEqual(rc, 0)
                self.assertIn("job=", buf.getvalue())

    def test_b6a1b_t7_ssh_fail_no_record(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                os.environ["FAKE_SSH_FAIL"] = "1"
                try:
                    with self.assertRaises(jobs.JobError) as ctx:
                        jobs.start(
                            root,
                            [sys.executable, "-c", "print(1)"],
                            tag="b6a1",
                            host=FAKE_HOST,
                        )
                finally:
                    os.environ.pop("FAKE_SSH_FAIL", None)
                self.assertIn("ssh fakehost", str(ctx.exception))
                self.assertIn("connect failed", str(ctx.exception))
                jobs_dir = os.path.join(root, ".packleader", "jobs")
                self.assertEqual(glob.glob(os.path.join(jobs_dir, "*.json")), [])
                self.assertEqual(glob.glob(os.path.join(jobs_dir, "*.pid")), [])

    def test_b6a1b_t8_missing_pid_no_ssh(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "print('hi')"],
                    tag="b6a1",
                    host=FAKE_HOST,
                )
                current = _wait_state(root, job_id)
                self.assertEqual((current.name, current.rc), ("DONE", 0))
                os.unlink(os.path.join(root, ".packleader", "jobs", job_id + ".pid"))
                os.environ["FAKE_SSH_FAIL"] = "1"
                try:
                    current2 = jobs.state(root, job_id)
                    stopped = jobs.stop(root, job_id)
                finally:
                    os.environ.pop("FAKE_SSH_FAIL", None)
                self.assertEqual(current2.name, "DIED")
                self.assertEqual(current2.detail, "no pid")
                self.assertFalse(stopped)


class Bl22cHostStartTest(unittest.TestCase):
    def test_bl22c_t6_host_cleanup_failure_kept(self):
        import builtins
        import glob
        from pathlib import Path
        from unittest import mock
        with temp_dir() as root:
            real_open = builtins.open

            def _fake_open(file, *args, **kwargs):
                try:
                    text = str(file)
                except Exception:
                    return real_open(file, *args, **kwargs)
                if text.endswith(".pid"):
                    raise OSError("cannot write pid")
                return real_open(file, *args, **kwargs)

            with mock.patch.object(
                remote_win, "start", return_value=4242
            ):
                with mock.patch.object(
                    remote_win, "stop",
                    side_effect=jobs.JobError("boom"),
                ):
                    with mock.patch.object(
                        builtins, "open", side_effect=_fake_open
                    ):
                        with self.assertRaises(jobs.JobError) as raised:
                            jobs.start(
                                root, ["x"],
                                host="h", host_os="windows",
                            )
            text = str(raised.exception)
            self.assertIn("cleanup stop failed: boom", text)
            self.assertIn("4242", text)
            self.assertIsInstance(raised.exception.__cause__, OSError)
            jobs_dir = Path(root) / ".packleader" / "jobs"
            self.assertEqual(
                len(glob.glob(str(jobs_dir / "*.json"))), 1
            )

    def test_bl22c_t7_host_cleanup_ok(self):
        import builtins
        import glob
        from pathlib import Path
        from unittest import mock
        with temp_dir() as root:
            real_open = builtins.open

            def _fake_open(file, *args, **kwargs):
                try:
                    text = str(file)
                except Exception:
                    return real_open(file, *args, **kwargs)
                if text.endswith(".pid"):
                    raise OSError("cannot write pid")
                return real_open(file, *args, **kwargs)

            with mock.patch.object(
                remote_win, "start", return_value=4242
            ):
                with mock.patch.object(
                    remote_win, "stop", return_value=True
                ):
                    with mock.patch.object(
                        builtins, "open", side_effect=_fake_open
                    ):
                        with self.assertRaises(OSError):
                            jobs.start(
                                root, ["x"],
                                host="h", host_os="windows",
                            )
            jobs_dir = Path(root) / ".packleader" / "jobs"
            self.assertEqual(
                glob.glob(str(jobs_dir / "*.json")), []
            )


if __name__ == "__main__":
    unittest.main()
