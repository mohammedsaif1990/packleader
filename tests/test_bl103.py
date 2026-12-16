"""BL-103 remote Windows host cmdlet result (T1-T3)."""

import os
import unittest
from unittest import mock

from packleader import remote_git
from packleader import worktree
from packleader.product import Host
from tests.support import temp_dir
from tests.test_remote_worktree import SHA40, _FakeRemote, _cap_call, _pack


def _win_host():
    return Host(
        name="box",
        ssh="box",
        os="windows",
        shell="powershell",
        work_root="C:/work",
        live_paths=(),
    )


def _posix_host():
    return Host(
        name="box",
        ssh="box",
        os="linux",
        shell="posix",
        work_root="/srv",
        live_paths=(),
    )


class T1MkdirTextTest(unittest.TestCase):
    def test_bl103_t1_mkdir_text(self):
        host = _win_host()
        sent = []

        def rec(remote_host, text):
            sent.append(text)
            return "__PL_RC=0"

        with mock.patch("packleader.remote_git._remote", side_effect=rec):
            result = remote_git.mkdir(host, "C:/work/o'brien/.packleader/run")
        self.assertEqual(result, ("", ""))
        self.assertEqual(len(sent), 1)
        self.assertEqual(
            sent[0],
            "New-Item -ItemType Directory -Force -Path "
            "'C:/work/o''brien/.packleader/run' 2>&1\n"
            "if ($?) { Write-Output \"__PL_RC=0\" } "
            "else { Write-Output \"__PL_RC=1\" }",
        )
        self.assertNotIn("$LASTEXITCODE", sent[0])

        def rec_denied(remote_host, text):
            return "New-Item : Access denied\n__PL_RC=1"

        with mock.patch("packleader.remote_git._remote", side_effect=rec_denied):
            result = remote_git.mkdir(host, "C:/work/o'brien/.packleader/run")
        self.assertEqual(result, (None, "New-Item : Access denied"))

        posix = _posix_host()
        posix_sent = []

        def rec_posix(remote_host, text):
            posix_sent.append(text)
            return "__PL_RC=0"

        with mock.patch("packleader.remote_git._remote", side_effect=rec_posix):
            remote_git.mkdir(posix, "/srv/x")
        self.assertEqual(len(posix_sent), 1)
        self.assertEqual(
            posix_sent[0],
            "mkdir -p /srv/x 2>&1\necho \"__PL_RC=$?\"",
        )


class T2WriteIgnoreTextTest(unittest.TestCase):
    def test_bl103_t2_write_ignore_text(self):
        host = _win_host()
        sent = []

        def rec(remote_host, text):
            sent.append(text)
            return "__PL_RC=0"

        with mock.patch("packleader.remote_git._remote", side_effect=rec):
            result = remote_git.write_ignore(host, "C:/work/app-wt/fix1")
        self.assertEqual(result, ("", ""))
        self.assertEqual(len(sent), 1)
        self.assertEqual(
            sent[0],
            "Set-Content -NoNewline -Path "
            "'C:/work/app-wt/fix1/.packleader/run/.gitignore' "
            "-Value '*' 2>&1\n"
            "if ($?) { Write-Output \"__PL_RC=0\" } "
            "else { Write-Output \"__PL_RC=1\" }",
        )
        self.assertNotIn("$LASTEXITCODE", sent[0])

        def rec_fail(remote_host, text):
            return "__PL_RC=1"

        with mock.patch("packleader.remote_git._remote", side_effect=rec_fail):
            result = remote_git.write_ignore(host, "C:/work/app-wt/fix1")
        self.assertEqual(result, (None, "write .gitignore exited 1"))

        posix = _posix_host()
        posix_sent = []

        def rec_posix(remote_host, text):
            posix_sent.append(text)
            return "__PL_RC=0"

        with mock.patch("packleader.remote_git._remote", side_effect=rec_posix):
            remote_git.write_ignore(posix, "/srv/app-wt/fix1")
        self.assertEqual(len(posix_sent), 1)
        self.assertEqual(
            posix_sent[0],
            "printf '*\\n' > /srv/app-wt/fix1/.packleader/run/.gitignore "
            "2>&1\necho \"__PL_RC=$?\"",
        )


class T3WorktreeAddOnWindowsHostTest(unittest.TestCase):
    def test_bl103_t3_worktree_add_on_windows_host(self):
        with temp_dir(prefix="pl-test-bl103-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "windows")
            fake = _FakeRemote(
                [
                    ("^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            sent = []

            def host_like(remote_host, text):
                sent.append(text)
                if "& git" in text:
                    return fake(remote_host, text)
                if "$LASTEXITCODE" in text:
                    return "__PL_RC="
                return "__PL_RC=0"

            with mock.patch("packleader.remote_git._remote", host_like):
                (code, out, err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn("branch fix1 from main", out)
            self.assertNotIn("__PL_RC=", err)
            self.assertEqual(
                sum(1 for text in sent if "if ($?) {" in text),
                2,
            )
            for text in sent:
                if "& git" not in text:
                    self.assertNotIn("$LASTEXITCODE", text)


if __name__ == "__main__":
    unittest.main()
