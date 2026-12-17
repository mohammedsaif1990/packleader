"""BL-145c remote red run links the round worktree's node_modules (T1-T6)."""

import unittest
from unittest import mock

from packleader import remote_git
from packleader.jobs import JobError
from packleader.product import Host
from tests.support import temp_dir
from tests.test_remote_verify import (
    _FakeRemote,
    _cap_run,
    _open_remote,
    _patched_jobs,
    _patched_remote,
    _posix_host,
    _red_pairs,
)


def _windows_host():
    return Host(
        name="box",
        ssh="box",
        os="windows",
        shell="powershell",
        work_root="C:/work",
        live_paths=(),
    )


class T1LinkPosixTest(unittest.TestCase):
    def test_bl145c_t1_link_dir_posix(self):
        host = _posix_host()
        src = "/srv/app-wt/fix1/node_modules"
        dest = "/srv/app-wt/.redbase-fix1-r1/node_modules"
        with _patched_remote([]) as fake:
            self.assertTrue(remote_git.link_dir(host, src, dest))
        self.assertEqual(len(fake.texts), 1)
        self.assertIn("ln -s", fake.texts[0])
        self.assertIn(src, fake.texts[0])
        self.assertIn(dest, fake.texts[0])


class T2LinkWindowsTest(unittest.TestCase):
    def test_bl145c_t2_link_dir_windows(self):
        host = _windows_host()
        src = "C:/work/a/node_modules"
        dest = "C:/work/red/node_modules"
        with _patched_remote([]) as fake:
            self.assertTrue(remote_git.link_dir(host, src, dest))
        self.assertEqual(len(fake.texts), 1)
        text = fake.texts[0]
        self.assertIn("mklink /J", text)
        self.assertIn("Test-Path -LiteralPath", text)
        self.assertIn("'C:\\work\\a\\node_modules'", text)
        self.assertNotIn("C:/work", text)


class T3LinkFailureTest(unittest.TestCase):
    def test_bl145c_t3_link_dir_failure(self):
        host = _posix_host()
        src = "/srv/app-wt/fix1/node_modules"
        dest = "/srv/app-wt/.redbase-fix1-r1/node_modules"
        with _patched_remote([("-L", "__PL_RC=1")]) as fake:
            self.assertFalse(remote_git.link_dir(host, src, dest))
        with _patched_remote([("ln -s", JobError("down"))]):
            self.assertFalse(remote_git.link_dir(host, src, dest))
        with self.assertRaises(ValueError):
            remote_git.link_dir(host, "a\nb", dest)


class T4UnlinkTest(unittest.TestCase):
    def test_bl145c_t4_unlink_dir(self):
        host = _posix_host()
        path = "/srv/app-wt/.redbase-fix1-r1/node_modules"
        with _patched_remote([]) as fake:
            self.assertIsNone(remote_git.unlink_dir(host, path))
        self.assertEqual(len(fake.texts), 1)
        self.assertIn("rm -f", fake.texts[0])
        self.assertIn(path, fake.texts[0])
        with _patched_remote([]) as fake:
            self.assertIsNone(
                remote_git.unlink_dir(_windows_host(), path)
            )
        self.assertIn("[IO.Directory]::Delete", fake.texts[0])
        with _patched_remote([("rm", JobError("down"))]):
            self.assertIsNone(remote_git.unlink_dir(host, path))
        with self.assertRaises(ValueError):
            remote_git.unlink_dir(host, "a\nb")


class T5RedRunLinkTest(unittest.TestCase):
    def test_bl145c_t5_red_run_links_and_unlinks(self):
        with temp_dir(prefix="pl-test-bl145c-t5-") as tmp:
            root, batch = _open_remote(tmp)
            red = "/srv/app-wt/.redbase-fix1-r1"
            red_nm = red + "/node_modules"
            with _patched_remote(_red_pairs()) as fake, _patched_jobs():
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 1)", out)
            add_at = next(
                pos
                for pos, text in enumerate(fake.texts)
                if "worktree add --detach" in text
            )
            link_at = [
                pos
                for pos, text in enumerate(fake.texts)
                if "ln -s" in text and red_nm in text
            ]
            self.assertTrue(link_at)
            self.assertGreater(link_at[0], add_at)
            rm_at = [
                pos
                for pos, text in enumerate(fake.texts)
                if "rm -f" in text and red_nm in text
            ]
            rem_at = [
                pos
                for pos, text in enumerate(fake.texts)
                if "worktree remove --force" in text
            ]
            self.assertTrue(rm_at)
            self.assertTrue(rem_at)
            self.assertLess(rm_at[-1], rem_at[-1])


class T6RedRunLinkFailedTest(unittest.TestCase):
    def test_bl145c_t6_red_run_link_failed(self):
        with temp_dir(prefix="pl-test-bl145c-t6-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = [("ln -s", "__PL_RC=1")] + _red_pairs()
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 1)", out)


if __name__ == "__main__":
    unittest.main()
