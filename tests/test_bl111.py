"""BL-111a remote worktree add left-behind message and resolve retry (T1-T4)."""

import os
import unittest
from unittest import mock

from packleader import worktree
from tests.support import temp_dir
from tests.test_remote_worktree import SHA40, _FakeRemote, _cap_call, _pack


class T1FailedMkdirTest(unittest.TestCase):
    def test_bl111_t1_failed_mkdir_names_what_is_left(self):
        with temp_dir(prefix="pl-test-bl111-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: no\n__PL_RC=128"),
                    ("mkdir -p", "mkdir: denied\n__PL_RC=1"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("were created on host box", err)
            self.assertIn("fix1", err)
            self.assertIn("mkdir: denied", err)
            self.assertIn("pl worktree remove fix1 --member app", err)
            self.assertIn("the branch stays", err)
            self.assertNotIn("worktree ", out)


class T2FailedIgnoreTest(unittest.TestCase):
    def test_bl111_t2_failed_ignore_file_names_what_is_left(self):
        with temp_dir(prefix="pl-test-bl111-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: no\n__PL_RC=128"),
                    ("printf", "denied\n__PL_RC=1"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("were created on host box", err)
            self.assertIn("--member app", err)
            self.assertIn("denied", err)


class T3RetryOnceTest(unittest.TestCase):
    def test_bl111_t3_one_dropped_connection_is_retried(self):
        with temp_dir(prefix="pl-test-bl111-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root)
            _pack(root, "linux")
            count = [0]

            def fake(host, text):
                if "^{commit}" in text:
                    count[0] += 1
                    if count[0] == 1:
                        return "ssh: connection reset\n__PL_RC=255"
                    return SHA40 + "\n__PL_RC=0"
                if "refs/heads/fix1" in text:
                    return "fatal: no\n__PL_RC=128"
                return "__PL_RC=0"

            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, _err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn("branch fix1 from main", out)
            self.assertEqual(count[0], 2)


class T4TwoFailuresTest(unittest.TestCase):
    def test_bl111_t4_two_failures_keep_the_ssh_text(self):
        with temp_dir(prefix="pl-test-bl111-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root)
            _pack(root, "linux")
            count = [0]

            def fake(host, text):
                if "^{commit}" in text:
                    count[0] += 1
                    return "ssh: connection reset\n__PL_RC=255"
                if "refs/heads/fix1" in text:
                    return "fatal: no\n__PL_RC=128"
                return "__PL_RC=0"

            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("cannot resolve main", err)
            self.assertIn("ssh: connection reset", err)
            self.assertEqual(count[0], 2)


if __name__ == "__main__":
    unittest.main()
