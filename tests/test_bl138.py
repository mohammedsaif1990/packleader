"""BL-138 remote worktree add fetches the base remote first (T1-T5)."""

import os
import unittest
from unittest import mock

from packleader import worktree
from tests.support import temp_dir
from tests.test_remote_worktree import SHA40
from tests.test_remote_worktree import _FakeRemote
from tests.test_remote_worktree import _cap_call
from tests.test_remote_worktree import _pack


class RemoteBaseFetchTest(unittest.TestCase):
    def test_bl138_t1_fetches_remote_before_rev_parse(self):
        with temp_dir(prefix="pl-test-bl138-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("git -C /srv/app remote", "origin\n__PL_RC=0"),
                    ("origin/main^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, _err) = _cap_call(
                    worktree.add, root, "fix1", "app", "origin/main"
                )
            self.assertEqual(code, 0)
            fetch_idx = next(
                i for i, text in enumerate(fake.texts) if "fetch --quiet origin" in text
            )
            commit_idx = next(
                i for i, text in enumerate(fake.texts) if "^{commit}" in text
            )
            self.assertLess(fetch_idx, commit_idx)

    def test_bl138_t2_failed_fetch_warns_and_carries_on(self):
        with temp_dir(prefix="pl-test-bl138-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("git -C /srv/app remote", "origin\n__PL_RC=0"),
                    (
                        "fetch --quiet origin",
                        "fatal: unable to access\n__PL_RC=128",
                    ),
                    ("origin/main^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(
                    worktree.add, root, "fix1", "app", "origin/main"
                )
            self.assertEqual(code, 0)
            self.assertIn("warning: could not fetch origin on host box", err)
            self.assertIn("origin/main may be stale", err)

    def test_bl138_t3_bare_base_falls_back_to_origin(self):
        with temp_dir(prefix="pl-test-bl138-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("origin/main^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("main^{commit}", "fatal: bad\n__PL_RC=128"),
                    ("git -C /srv/app remote", "origin\n__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, _err) = _cap_call(
                    worktree.add, root, "fix1", "app", "main"
                )
            self.assertEqual(code, 0)
            self.assertIn("no local main on host box; used origin/main", out)
            self.assertIn("branch fix1 from origin/main", out)

    def test_bl138_t4_non_remote_prefix_is_not_fetched(self):
        with temp_dir(prefix="pl-test-bl138-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("git -C /srv/app remote", "origin\n__PL_RC=0"),
                    ("feature/x^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, _err) = _cap_call(
                    worktree.add, root, "fix1", "app", "feature/x"
                )
            self.assertEqual(code, 0)
            self.assertFalse(any("fetch" in text for text in fake.texts))

    def test_bl138_t5_failed_fallback_keeps_cannot_resolve(self):
        with temp_dir(prefix="pl-test-bl138-t5-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("git -C /srv/app remote", "origin\n__PL_RC=0"),
                    ("^{commit}", "fatal: bad\n__PL_RC=128"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(
                    worktree.add, root, "fix1", "app", "main"
                )
            self.assertEqual(code, 2)
            self.assertIn("cannot resolve main", err)


if __name__ == "__main__":
    unittest.main()
