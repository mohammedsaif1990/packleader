"""POSIX host job tests through the fake host (BL-40, T1-T9)."""

import glob
import io
import json
import os
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stderr
from unittest import mock

from packleader import cli
from packleader import jobs
from packleader import remote_posix
from packleader import remote_win
from tests.support import temp_dir
from tests.test_remote_win import _FakeCwd, FAKE_HOST


def _wait_state(root, job_id, timeout=30.0):
    deadline = time.time() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name != "RUNNING":
            return current
        if time.time() >= deadline:
            raise AssertionError("job %s still RUNNING after %s s" % (job_id, timeout))
        time.sleep(0.2)


def _read_pid(root, job_id):
    with open(
        os.path.join(root, ".packleader", "jobs", job_id + ".pid"),
        encoding="utf-8",
    ) as handle:
        return int(handle.read().strip())


@unittest.skipUnless(os.name == "posix", "needs sh")
class RemotePosixTest(unittest.TestCase):
    def test_bl40_t1_start_output_json(self):
        with _FakeCwd(self) as login:
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "print('px')"],
                    tag="bl40",
                    host=FAKE_HOST,
                    host_os="posix",
                )
                current = _wait_state(root, job_id)
                self.assertEqual(current.name, "DONE")
                self.assertEqual(current.rc, 0)
                self.assertTrue(
                    os.path.isfile(
                        os.path.join(login, ".packleader", "jobs", job_id + ".sh")
                    )
                )
                self.assertIn("px", jobs.output(root, job_id))
                with open(
                    os.path.join(root, ".packleader", "jobs", job_id + ".json"),
                    encoding="utf-8",
                ) as handle:
                    data = json.load(handle)
                self.assertEqual(data.get("host_os"), "posix")

    def test_bl40_t2_quoting_hostile_args(self):
        args = ["a b", "it's", "$HOME", "`x`", "a;b&c|d", "100%", "\u00e9"]
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "import sys; print(sys.argv[1:])"] + args,
                    tag="bl40",
                    host=FAKE_HOST,
                    host_os="posix",
                )
                current = _wait_state(root, job_id)
                self.assertEqual((current.name, current.rc), ("DONE", 0))
                self.assertEqual(jobs.output(root, job_id).strip(), repr(args))

    def test_bl40_t3_failed_cd(self):
        with _FakeCwd(self) as login:
            with temp_dir() as root:
                missing = os.path.join(login, "bl40-no-such-dir")
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "print('px')"],
                    tag="bl40",
                    host=FAKE_HOST,
                    host_os="posix",
                    cwd=missing,
                )
                current = _wait_state(root, job_id)
                self.assertEqual(current.name, "DONE")
                self.assertEqual(current.rc, 127)
                self.assertIn("cannot cd", jobs.output(root, job_id))

    def test_bl40_t4_stop_sleep(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "import time; time.sleep(30)"],
                    tag="bl40",
                    host=FAKE_HOST,
                    host_os="posix",
                )
                pid = _read_pid(root, job_id)
                deadline = time.time() + 10.0
                stopped = jobs.stop(root, job_id)
                self.assertTrue(stopped)
                self.assertLessEqual(time.time(), deadline)
                current = jobs.state(root, job_id)
                self.assertNotEqual(current.name, "RUNNING")
                out = remote_posix.run_sh(
                    FAKE_HOST,
                    "kill -0 %d 2>/dev/null && echo A || echo B" % pid,
                )
                self.assertEqual(out, "B")

    def test_bl40_t11_stop_kills_child(self):
        with _FakeCwd(self) as login:
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    ["sh", "-c", "sleep 300 & echo $! > child.pid; wait"],
                    tag="bl40",
                    host=FAKE_HOST,
                    host_os="posix",
                    cwd=login,
                )
                child_path = os.path.join(login, "child.pid")
                child_pid = None
                deadline = time.time() + 10.0
                while child_pid is None:
                    try:
                        with open(child_path, encoding="utf-8") as handle:
                            text = handle.read().strip()
                        if text:
                            child_pid = int(text)
                    except (OSError, ValueError):
                        child_pid = None
                    if child_pid is None:
                        if time.time() >= deadline:
                            raise AssertionError("child.pid never appeared")
                        time.sleep(0.2)
                try:
                    self.assertTrue(jobs.stop(root, job_id))
                    gone_by = time.time() + 5.0
                    while True:
                        try:
                            os.kill(child_pid, 0)
                        except ProcessLookupError:
                            break
                        except PermissionError:
                            pass
                        if time.time() >= gone_by:
                            raise AssertionError(
                                "child %d still running after stop" % child_pid
                            )
                        time.sleep(0.2)
                finally:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        alive = False
                    except PermissionError:
                        alive = True
                    else:
                        alive = True
                    if alive:
                        try:
                            os.kill(child_pid, 9)
                        except OSError:
                            pass

    def test_bl40_t5_nonzero_rc(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                job_id = jobs.start(
                    root,
                    [sys.executable, "-c", "import sys; sys.exit(3)"],
                    tag="bl40",
                    host=FAKE_HOST,
                    host_os="posix",
                )
                current = _wait_state(root, job_id)
                self.assertEqual(current.name, "DONE")
                self.assertEqual(current.rc, 3)

    def test_bl72_t1_stop_kills_grandchild_of_non_leader(self):
        with _FakeCwd(self) as login:
            script = r"""sh -c 'sh -c "sleep 300 & echo \$! > child.pid; wait"; :' & echo $! > root.pid; wait"""
            proc = subprocess.Popen(["sh", "-c", script], cwd=login)
            try:
                root_pid = None
                child_pid = None
                deadline = time.time() + 10.0
                while True:
                    try:
                        with open(
                            os.path.join(login, "root.pid"), encoding="utf-8"
                        ) as handle:
                            text = handle.read().strip()
                        if text:
                            root_pid = int(text)
                    except (OSError, ValueError):
                        root_pid = None
                    try:
                        with open(
                            os.path.join(login, "child.pid"), encoding="utf-8"
                        ) as handle:
                            text = handle.read().strip()
                        if text:
                            child_pid = int(text)
                    except (OSError, ValueError):
                        child_pid = None
                    if root_pid is not None and child_pid is not None:
                        break
                    if time.time() >= deadline:
                        raise AssertionError("root.pid/child.pid never appeared")
                    time.sleep(0.2)
                self.assertTrue(remote_posix.stop(FAKE_HOST, "j1", root_pid))
                gone_by = time.time() + 5.0
                while True:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        break
                    except PermissionError:
                        pass
                    if time.time() >= gone_by:
                        raise AssertionError(
                            "grandchild %d still running after stop" % child_pid
                        )
                    time.sleep(0.2)
            finally:
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    pass
                except TypeError:
                    pass
                except PermissionError:
                    try:
                        os.kill(child_pid, 9)
                    except OSError:
                        pass
                else:
                    try:
                        os.kill(child_pid, 9)
                    except OSError:
                        pass
                proc.wait(timeout=10)


class RemotePosixStopScriptTest(unittest.TestCase):
    def test_bl72_t2_stop_script_collects_tree(self):
        with mock.patch.object(
            remote_posix, "run_sh", mock.Mock(return_value="STOPPED\n")
        ) as m:
            self.assertTrue(remote_posix.stop("h", "j", 123))
        self.assertEqual(m.call_count, 1)
        script = m.call_args[0][1]
        self.assertIn("ps -A -o pid= -o ppid=", script)
        self.assertIn("kill -TERM 123 $tree", script)
        self.assertIn("kill -KILL 123 $tree", script)
        self.assertNotIn("pkill", script)


class RemotePosixUnitTest(unittest.TestCase):
    def test_bl40_t6_probe_replies(self):
        cases = [
            ("Linux\n", "posix"),
            ("Darwin", "posix"),
            ("MINGW64_NT-10.0", "windows"),
            ("", "windows"),
        ]
        for reply, want in cases:
            with mock.patch.object(remote_win, "_run", return_value=reply) as m:
                self.assertEqual(remote_posix.probe(FAKE_HOST), want)
                self.assertEqual(m.call_args[0][-1][-2:], [FAKE_HOST, "uname -s"])
        with mock.patch.object(
            remote_win, "_run", side_effect=jobs.JobError("ssh x: boom")
        ) as m:
            self.assertEqual(remote_posix.probe(FAKE_HOST), "windows")
            self.assertEqual(m.call_args[0][-1][-2:], [FAKE_HOST, "uname -s"])

    def test_bl40_t7_host_runner_dispatch(self):
        self.assertIs(jobs._host_runner({}), remote_win)
        self.assertIs(jobs._host_runner({"host_os": "windows"}), remote_win)
        self.assertIs(jobs._host_runner({"host_os": "posix"}), remote_posix)

    def test_bl40_t10_run_stdin_lf(self):
        argv = [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write(repr(sys.stdin.buffer.read()))",
        ]
        self.assertEqual(
            remote_win._run("h", argv, input="a\nb\n"), "b'a\\nb\\n'"
        )
        self.assertEqual(
            remote_win._run("h", argv, input="é\n"),
            repr("é\n".encode("utf-8")),
        )

    def test_bl40_t8_rejected_chars_and_dirs(self):
        with _FakeCwd(self):
            with mock.patch.object(
                remote_posix, "run_sh", side_effect=AssertionError("no ssh")
            ) as m:
                with temp_dir() as root:
                    with self.assertRaises(jobs.JobError) as ctx:
                        jobs.start(
                            root,
                            ["echo", "a\nb"],
                            tag="bl40",
                            host=FAKE_HOST,
                            host_os="posix",
                        )
                    self.assertEqual(
                        str(ctx.exception),
                        "unsupported character in remote command: %s" % repr("\n"),
                    )
                    self.assertEqual(
                        glob.glob(
                            os.path.join(root, ".packleader", "jobs", "*.json")
                        ),
                        [],
                    )
                with temp_dir() as root:
                    with self.assertRaises(jobs.JobError) as ctx:
                        jobs.start(
                            root,
                            ["echo", "hi"],
                            tag="bl40",
                            host=FAKE_HOST,
                            host_os="posix",
                            cwd="/x\ny",
                        )
                    self.assertEqual(
                        str(ctx.exception),
                        "unsupported character in remote command: %s" % repr("\n"),
                    )
                    self.assertEqual(
                        glob.glob(
                            os.path.join(root, ".packleader", "jobs", "*.json")
                        ),
                        [],
                    )
                with temp_dir() as root:
                    with self.assertRaises(jobs.JobError) as ctx:
                        jobs.start(
                            root,
                            ["echo", "hi"],
                            tag="bl40",
                            host=FAKE_HOST,
                            host_os="posix",
                            host_dir="rel/dir",
                        )
                    self.assertEqual(
                        str(ctx.exception), "unsupported host dir: rel/dir"
                    )
                    self.assertEqual(
                        glob.glob(
                            os.path.join(root, ".packleader", "jobs", "*.json")
                        ),
                        [],
                    )
                with temp_dir() as root:
                    with self.assertRaises(jobs.JobError) as ctx:
                        jobs.start(
                            root,
                            ["echo", "hi"],
                            tag="bl40",
                            host=FAKE_HOST,
                            host_os="posix",
                            host_dir="/a'b",
                        )
                    self.assertEqual(
                        str(ctx.exception), "unsupported host dir: /a'b"
                    )
                    self.assertEqual(
                        glob.glob(
                            os.path.join(root, ".packleader", "jobs", "*.json")
                        ),
                        [],
                    )
                self.assertEqual(m.call_count, 0)
            with temp_dir() as root:
                with self.assertRaises(jobs.JobError) as ctx:
                    jobs.start(
                        root,
                        ["echo", "hi"],
                        tag="bl40",
                        host=FAKE_HOST,
                        host_os="mac",
                    )
                self.assertEqual(
                    str(ctx.exception), "host os must be windows or posix"
                )

    def test_bl40_t9_cli_host_os(self):
        with temp_dir() as root:
            buf = io.StringIO()
            with redirect_stderr(buf):
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(
                        ["job", "start", "--root", root, "--host-os", "posix", "--", "x"]
                    )
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("--host-os needs --host", buf.getvalue())
        with temp_dir() as root:
            buf = io.StringIO()
            with redirect_stderr(buf):
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(
                        [
                            "job",
                            "start",
                            "--root",
                            root,
                            "--host",
                            FAKE_HOST,
                            "--host-os",
                            "bsd",
                            "--",
                            "x",
                        ]
                    )
            self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
