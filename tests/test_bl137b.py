"""BL-137b: remote EOL check runs on Windows hosts (T1-T6)."""

import base64
import os
import shutil
import subprocess
import types
import unittest
from pathlib import Path
from unittest import mock

from packleader import remote_git
from tests.support import temp_dir
from tests.test_remote_verify import (
    _cap_run,
    _open_remote,
    _pairs,
    _patched_jobs,
    _patched_remote,
)
from tests.test_verify import _git


def _windows_host():
    return types.SimpleNamespace(os="windows", name="box", ssh="box")


class T1RealPowerShellTest(unittest.TestCase):
    def test_bl137b_t1_real_powershell(self):
        if not (
            os.name == "nt"
            and shutil.which("powershell")
            and shutil.which("git")
        ):
            self.skipTest("needs Windows PowerShell and git")
        with temp_dir(prefix="pl-test-bl137b-t1-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "core.autocrlf", "false")
            _git(repo, "config", "user.email", "bl137b@example.com")
            _git(repo, "config", "user.name", "BL137b")
            (repo / "lf.txt").write_bytes(b"a\n")
            (repo / "crlf.txt").write_bytes(b"a\r\n")
            _git(repo, "add", "lf.txt", "crlf.txt")
            _git(repo, "commit", "-m", "base")
            base_sha = _git(repo, "rev-parse", "HEAD").strip()
            (repo / "lf.txt").write_bytes(b"a\nb\r\n")
            (repo / "crlf.txt").write_bytes(b"a\r\nb\r\n")
            (repo / "new.txt").write_bytes(b"x\r\n")
            _git(repo, "add", "lf.txt", "crlf.txt", "new.txt")
            _git(repo, "commit", "-m", "new")
            new_sha = _git(repo, "rev-parse", "HEAD").strip()

            def _fake_ps(host, text):
                full = "$ProgressPreference = 'SilentlyContinue'\n" + text
                joined = "\r\n".join(full.splitlines())
                encoded = base64.b64encode(
                    joined.encode("utf-16-le")
                ).decode("ascii")
                proc = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-NonInteractive",
                        "-EncodedCommand",
                        encoded,
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                return proc.stdout.decode("utf-8", errors="replace")

            host = _windows_host()
            with mock.patch(
                "packleader.remote_git._remote", _fake_ps,
            ):
                found = remote_git.cr_paths(
                    host, repo.as_posix(), base_sha, new_sha,
                )
            self.assertEqual(found, ["lf.txt", "new.txt"])


class T2WindowsScriptTest(unittest.TestCase):
    def test_bl137b_t2_windows_script(self):
        host = _windows_host()
        seen = []

        def _fake(host, text):
            seen.append(text)
            return "b.txt\r\na.txt\r\n__PL_RC=0"

        with mock.patch("packleader.remote_git._remote", _fake):
            found = remote_git.cr_paths(
                host, "C:/w", "a" * 40, "b" * 40,
            )
        self.assertEqual(found, ["a.txt", "b.txt"])
        self.assertTrue(seen)
        text = seen[-1]
        self.assertIn("ReadAllText", text)
        self.assertIn("-U0", text)
        self.assertIn("grep -q -e", text)
        self.assertNotIn("--unified=0", text)
        self.assertNotIn("sort -u", text)


class T3DiffFailureTest(unittest.TestCase):
    def test_bl137b_t3_diff_failure(self):
        host = _windows_host()

        def _fake(host, text):
            return "fatal: bad object\n__PL_RC=128"

        with mock.patch("packleader.remote_git._remote", _fake):
            found = remote_git.cr_paths(
                host, "C:/w", "a" * 40, "b" * 40,
            )
        self.assertIsNone(found)


class T4WindowsCrFailTest(unittest.TestCase):
    def test_bl137b_t4_windows_cr_fail(self):
        with temp_dir(prefix="pl-test-bl137b-t4-") as tmp:
            root, batch = _open_remote(tmp, os_name="windows")
            pairs = _pairs(
                extra=(("ReadAllText", "src/a.py\n__PL_RC=0"),),
            )
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL src/a.py: added line ends with CR", out,
            )
            self.assertNotIn("FLAG eol", out)


class T5WindowsNotCheckedTest(unittest.TestCase):
    def test_bl137b_t5_windows_not_checked(self):
        with temp_dir(prefix="pl-test-bl137b-t5-") as tmp:
            root, batch = _open_remote(tmp, os_name="windows")
            pairs = _pairs(
                extra=(
                    ("ReadAllText", "fatal: bad object\n__PL_RC=128"),
                ),
            )
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL eol: not checked on host box; run git -C ", out,
            )
            self.assertIn("diff -U0", out)


class T6WindowsNoFlagTest(unittest.TestCase):
    def test_bl137b_t6_windows_no_flag(self):
        with temp_dir(prefix="pl-test-bl137b-t6-") as tmp:
            root, batch = _open_remote(tmp, os_name="windows")
            pairs = _pairs()
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 0, out + err)
            fails = [
                line for line in out.splitlines()
                if line.startswith("FAIL ")
            ]
            self.assertEqual(fails, [])
            self.assertNotIn("FLAG eol", out)


if __name__ == "__main__":
    unittest.main()
