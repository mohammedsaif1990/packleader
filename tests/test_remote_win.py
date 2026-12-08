"""SSH/SCP transport tests through the fake host (B6a-1a, T1-T6)."""

import glob
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from packleader import remote_win
from tests.support import temp_dir

FAKE_HOST = "fakehost"


def _fake_env():
    fake_path = str(Path(__file__).resolve().parent / "fake_ssh.py")
    return (
        json.dumps([sys.executable, fake_path, "ssh"]),
        json.dumps([sys.executable, fake_path, "scp"]),
    )


class _FakeCwd:
    """temp_dir as process cwd (the fake's login dir), env vars set."""

    def __init__(self, test):
        self.test = test

    def __enter__(self):
        self.dir = temp_dir()
        self.path = self.dir.__enter__()
        self.old_cwd = os.getcwd()
        os.chdir(self.path)
        self.old_ssh = os.environ.get("PACKLEADER_SSH")
        self.old_scp = os.environ.get("PACKLEADER_SCP")
        self.old_fail = os.environ.get("FAKE_SSH_FAIL")
        ssh, scp = _fake_env()
        os.environ["PACKLEADER_SSH"] = ssh
        os.environ["PACKLEADER_SCP"] = scp
        os.environ.pop("FAKE_SSH_FAIL", None)
        return self.path

    def __exit__(self, *exc):
        if self.old_fail is None:
            os.environ.pop("FAKE_SSH_FAIL", None)
        else:
            os.environ["FAKE_SSH_FAIL"] = self.old_fail
        if self.old_ssh is None:
            os.environ.pop("PACKLEADER_SSH", None)
        else:
            os.environ["PACKLEADER_SSH"] = self.old_ssh
        if self.old_scp is None:
            os.environ.pop("PACKLEADER_SCP", None)
        else:
            os.environ["PACKLEADER_SCP"] = self.old_scp
        os.chdir(self.old_cwd)
        self.dir.__exit__(*exc)
        return False


@unittest.skipUnless(os.name == "nt", "needs PowerShell")
class RemoteWinTest(unittest.TestCase):
    def test_b6a1a_t1_run_ps_hello(self):
        with _FakeCwd(self) as login:
            orig_mkstemp = tempfile.mkstemp
            seen = []

            def _capture(*args, **kwargs):
                result = orig_mkstemp(*args, **kwargs)
                seen.append(result)
                return result

            with mock.patch.object(
                tempfile, "mkstemp", side_effect=_capture
            ):
                out = remote_win.run_ps(FAKE_HOST, "Write-Output hello")
            self.assertEqual(out, "hello")
            self.assertNotIn("**", out)
            tmp_path = seen[0][1]
            self.assertFalse(os.path.exists(tmp_path))
            leftover = glob.glob(
                os.path.join(login, ".packleader", "jobs", "s-*.ps1")
            )
            self.assertEqual(leftover, [])

    def test_b6a1a_t2_dollar_by_file(self):
        with _FakeCwd(self):
            out = remote_win.run_ps(
                FAKE_HOST, "$x = 'a' + '$'; Write-Output $x"
            )
            self.assertEqual(out, "a$")

    def test_b6a1a_t3_ensure_dir_twice(self):
        with _FakeCwd(self) as login:
            remote_win.ensure_dir(FAKE_HOST)
            remote_win.ensure_dir(FAKE_HOST)
            self.assertTrue(
                os.path.isdir(os.path.join(login, ".packleader", "jobs"))
            )

    def test_b6a1a_t4_failure_drops_banner(self):
        with _FakeCwd(self):
            os.environ["FAKE_SSH_FAIL"] = "1"
            try:
                with self.assertRaises(jobs.JobError) as ctx:
                    remote_win.run_ps(FAKE_HOST, "Write-Output x")
            finally:
                os.environ.pop("FAKE_SSH_FAIL", None)
            self.assertEqual(str(ctx.exception), "ssh fakehost: connect failed")

    def test_b6a1a_t5_bad_env_and_defaults(self):
        with _FakeCwd(self):
            os.environ["PACKLEADER_SSH"] = '"ssh"'
            try:
                with self.assertRaises(jobs.JobError) as ctx:
                    remote_win.ssh_argv()
            finally:
                ssh, _ = _fake_env()
                os.environ["PACKLEADER_SSH"] = ssh
            self.assertIn("PACKLEADER_SSH", str(ctx.exception))
            old_ssh = os.environ.pop("PACKLEADER_SSH")
            old_scp = os.environ.pop("PACKLEADER_SCP")
            try:
                self.assertEqual(remote_win.ssh_argv(), ["ssh"])
                self.assertEqual(remote_win.scp_argv(), ["scp"])
            finally:
                os.environ["PACKLEADER_SSH"] = old_ssh
                os.environ["PACKLEADER_SCP"] = old_scp

    def test_b6a1a_t6_fetch_hit_and_miss(self):
        with _FakeCwd(self) as login:
            remote_win.ensure_dir(FAKE_HOST)
            with open(
                os.path.join(login, ".packleader", "jobs", "a.txt"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write("hi")
            target = os.path.join(login, "b.txt")
            remote_win.fetch(FAKE_HOST, "a.txt", target)
            with open(target, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "hi")
            with self.assertRaises(jobs.JobError) as ctx:
                remote_win.fetch(FAKE_HOST, "none.txt", target)
            self.assertTrue(str(ctx.exception).startswith("ssh fakehost:"))


if __name__ == "__main__":
    unittest.main()
