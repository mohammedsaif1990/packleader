"""BL-134c remote worktree add initialises submodules on the member host."""

import os
import unittest
from unittest import mock

from packleader import worktree
from packleader.jobs import JobError
from tests.support import temp_dir
from tests.test_remote_worktree import SHA40
from tests.test_remote_worktree import _FakeRemote
from tests.test_remote_worktree import _cap_call
from tests.test_remote_worktree import _pack


def _base_pairs():
    return [
        ("main^{commit}", SHA40 + "\n__PL_RC=0"),
        ("worktree list --porcelain", "__PL_RC=0"),
        ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
        ("worktree add -b fix1", "__PL_RC=0"),
    ]


class RemoteSubmoduleTest(unittest.TestCase):
    def test_bl134c_t1_linux_runs_submodule_update_after_add(self):
        with temp_dir(prefix="pl-test-bl134c-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(_base_pairs())
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, _err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            want = "git -C /srv/app-wt/fix1 submodule update --init --recursive"
            add_want = "worktree add -b fix1"
            add_idx = max(i for i, text in enumerate(fake.texts) if add_want in text)
            sub_idx = max(i for i, text in enumerate(fake.texts) if want in text)
            self.assertGreater(sub_idx, add_idx)

    def test_bl134c_t2_linux_warns_but_keeps_worktree(self):
        with temp_dir(prefix="pl-test-bl134c-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [("submodule update", "fatal: boom\n__PL_RC=1")] + _base_pairs()
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn(
                "warning: submodule init failed on host box: fatal: boom", err
            )
            self.assertIn("worktree /srv/app-wt/fix1", out)

    def test_bl134c_t3_windows_runs_submodule_update(self):
        with temp_dir(prefix="pl-test-bl134c-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "windows")
            fake = _FakeRemote(_base_pairs())
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, _err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            want = "'submodule' 'update' '--init' '--recursive'"
            self.assertTrue(any(want in text for text in fake.texts))

    def test_bl134c_t4_linux_ssh_failure_warns_but_keeps_worktree(self):
        with temp_dir(prefix="pl-test-bl134c-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [("submodule update", JobError("ssh box: down"))] + _base_pairs()
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn(
                "submodule init failed on host box: ssh box: down", err
            )


if __name__ == "__main__":
    unittest.main()
