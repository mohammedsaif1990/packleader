"""BL-75a remote worktree add/list/remove and put (T1-T8)."""

import contextlib
import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import put
from packleader import remote_git
from packleader import worktree
from packleader.jobs import JobError
from packleader.judge import history as _history
from packleader.pipeline import state
from tests.support import temp_dir


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _pack(root, os_name="linux", member_path=None, ssh="box"):
    if member_path is None:
        member_path = "/srv/app" if os_name != "windows" else "C:/work/app"
    work_root = "/srv" if os_name != "windows" else "C:/work"
    pack_dir = os.path.join(root, ".packleader")
    os.makedirs(pack_dir, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[hosts.box]",
        'ssh = "%s"' % ssh,
        'os = "%s"' % os_name,
        'work_root = "%s"' % work_root,
        "",
        "[members.app]",
        'role = "api"',
        'base = "main"',
        'path = "%s"' % member_path,
        'host = "box"',
        "",
    ]
    _write(os.path.join(pack_dir, "product.toml"), "\n".join(lines))
    return root


class _FakeRemote:
    def __init__(self, pairs):
        self.pairs = list(pairs)
        self.texts = []

    def __call__(self, host, text):
        self.texts.append(text)
        for sub, reply in self.pairs:
            if sub in text:
                if isinstance(reply, Exception):
                    raise reply
                return reply
        return "__PL_RC=0"


def _cap_call(func, *args, **kwargs):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = func(*args, **kwargs)
    return result, out.getvalue(), err.getvalue()


def _put_files(root, batch_name="01-x"):
    batch_dir = os.path.join(root, "audit", batch_name)
    os.makedirs(batch_dir, exist_ok=True)
    brief = os.path.join(batch_dir, "brief_app_r1.md")
    _write(brief, "# brief\n\nDo it.\n")
    with open(brief, "rb") as handle:
        sha = hashlib.sha1(handle.read()).hexdigest()
    hist_dir = str(_history.state_dir(root, brief))
    os.makedirs(hist_dir, exist_ok=True)
    _write(hist_dir + os.sep + "history.json", json.dumps([{"result": "ok", "doc_sha1": sha}]) + "\n")
    return batch_dir, brief, sha


SHA40 = "abc123" * 6 + "abcd"


class T1AddPosixTest(unittest.TestCase):
    def test_bl75a_t1_add_posix(self):
        with temp_dir(prefix="pl-test-bl75a-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote(
                [
                    ("main^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, _err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn("worktree /srv/app-wt/fix1", out)
            self.assertIn("branch fix1 from main", out)
            self.assertIn("host box", out)
            want = "git -C /srv/app worktree add -b fix1 /srv/app-wt/fix1 %s" % SHA40
            self.assertTrue(any(want in text for text in fake.texts))


class T2AddWindowsQuotesTest(unittest.TestCase):
    def test_bl75a_t2_add_windows_quotes(self):
        with temp_dir(prefix="pl-test-bl75a-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "windows", member_path="C:/work/o'brien")
            fake = _FakeRemote(
                [
                    ("^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", "fatal: not found\n__PL_RC=128"),
                    ("worktree add -b fix1", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, _err) = _cap_call(worktree.add, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertTrue(any("o''brien" in text for text in fake.texts))


class T3AddErrorsTest(unittest.TestCase):
    def test_bl75a_t3_add_errors(self):
        with temp_dir(prefix="pl-test-bl75a-t3-") as tmp:
            bad_base = os.path.join(tmp, "badbase")
            os.makedirs(bad_base, exist_ok=True)
            _pack(bad_base, "linux")
            fake = _FakeRemote([("rev-parse", "fatal: bad\n__PL_RC=128")])
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.add, bad_base, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("cannot resolve", err)

            has_branch = os.path.join(tmp, "hasbranch")
            os.makedirs(has_branch, exist_ok=True)
            _pack(has_branch, "linux")
            fake = _FakeRemote(
                [
                    ("main^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", "__PL_RC=0"),
                    ("refs/heads/fix1", SHA40 + "\n__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.add, has_branch, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("branch fix1 exists", err)

            listed = os.path.join(tmp, "listed")
            os.makedirs(listed, exist_ok=True)
            _pack(listed, "linux")
            porcelain = (
                "worktree /srv/app\nHEAD aaa\nbranch refs/heads/main\n\n"
                "worktree /srv/app-wt/fix1\nHEAD bbb\nbranch refs/heads/fix1\n\n__PL_RC=0"
            )
            fake = _FakeRemote(
                [
                    ("main^{commit}", SHA40 + "\n__PL_RC=0"),
                    ("worktree list --porcelain", porcelain),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.add, listed, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("exists", err)

            no_ssh = os.path.join(tmp, "nossh")
            os.makedirs(no_ssh, exist_ok=True)
            pack_dir = os.path.join(no_ssh, ".packleader")
            os.makedirs(pack_dir, exist_ok=True)
            _write(
                os.path.join(pack_dir, "product.toml"),
                "\n".join(
                    [
                        'version = "0.0.1"',
                        "schema = 1",
                        'product = "demo"',
                        "",
                        "[hosts.box]",
                        'os = "linux"',
                        'work_root = "/srv"',
                        "",
                        "[members.app]",
                        'role = "api"',
                        'base = "main"',
                        'path = "/srv/app"',
                        'host = "box"',
                        "",
                    ]
                ),
            )
            (code, _out, err) = _cap_call(worktree.add, no_ssh, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("ssh", err.lower())

            rel = os.path.join(tmp, "rel")
            os.makedirs(rel, exist_ok=True)
            _pack(rel, "linux", member_path="rel/path")
            (code, _out, err) = _cap_call(worktree.add, rel, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("absolute", err)


class T4ListAndRemoveTest(unittest.TestCase):
    PORCELAIN = (
        "worktree /srv/app\nHEAD aaa\nbranch refs/heads/main\n\n"
        "worktree /srv/app-wt/fix2\nHEAD bbb\nbranch refs/heads/fix2\n\n"
        "worktree /srv/app-wt/fix1\nHEAD ccc\nbranch refs/heads/fix1\n\n__PL_RC=0"
    )

    def test_bl75a_t4_list_and_remove(self):
        with temp_dir(prefix="pl-test-bl75a-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            fake = _FakeRemote([("worktree list --porcelain", self.PORCELAIN)])
            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, _err) = _cap_call(worktree.listing, root, "app")
            self.assertEqual(code, 0)
            rows = [line for line in out.splitlines() if line.strip()]
            self.assertEqual(len(rows), 2)
            self.assertTrue(rows[0].startswith("fix1 "))
            self.assertTrue(rows[1].startswith("fix2 "))

            dirty_list = (
                "worktree /srv/app\nHEAD aaa\nbranch refs/heads/main\n\n"
                "worktree /srv/app-wt/fix1\nHEAD ccc\nbranch refs/heads/fix1\n\n__PL_RC=0"
            )
            fake = _FakeRemote(
                [
                    ("worktree list --porcelain", dirty_list),
                    ("status --porcelain", " M x.txt\n__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, _out, err) = _cap_call(worktree.remove, root, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("has changes", err)

            fake = _FakeRemote(
                [
                    ("worktree list --porcelain", dirty_list),
                    ("status --porcelain", "__PL_RC=0"),
                    ("worktree remove", "__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake):
                (code, out, _err) = _cap_call(worktree.remove, root, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn("removed", out)
            self.assertIn("branch fix1 kept", out)


class T5RcMarkerTest(unittest.TestCase):
    def test_bl75a_t5_rc_marker(self):
        from packleader.product import Host

        host = Host(
            name="box",
            ssh="box",
            os="linux",
            shell="posix",
            work_root="/srv",
            live_paths=(),
        )
        with mock.patch(
            "packleader.remote_git._remote",
            return_value="fatal: bad\n__PL_RC=128",
        ):
            out, msg = remote_git.run_git(host, "/srv/app", "rev-parse", "HEAD")
        self.assertIsNone(out)
        self.assertTrue(msg)
        with mock.patch(
            "packleader.remote_git._remote",
            side_effect=JobError("boom"),
        ):
            out, msg = remote_git.run_git(host, "/srv/app", "rev-parse", "HEAD")
        self.assertIsNone(out)
        self.assertIn("boom", msg)
        with self.assertRaises(ValueError):
            remote_git.run_git(host, "/srv/app", "bad\narg")


class T6PutRemoteTest(unittest.TestCase):
    def test_bl75a_t6_put_remote(self):
        with temp_dir(prefix="pl-test-bl75a-t6-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            batch_dir, brief, _sha = _put_files(root)
            base_sha = "d" * 40
            fake = _FakeRemote(
                [
                    ("rev-parse --git-dir", ".git\n__PL_RC=0"),
                    ("rev-parse HEAD", base_sha + "\n__PL_RC=0"),
                ]
            )
            calls = []

            def _fake_scp(argv):
                calls.append(list(argv))
                return (0, "")

            with mock.patch("packleader.remote_git._remote", fake), mock.patch(
                "packleader.remote_git._scp", _fake_scp
            ):
                (code, out, _err) = _cap_call(put.run, root, batch_dir, brief, "fix1", "app")
            self.assertEqual(code, 0)
            self.assertIn("on box", out)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][-2], brief)
            self.assertEqual(
                calls[0][-1],
                "box:/srv/app-wt/fix1/.packleader/run/brief_app_r1.md",
            )
            with open(
                os.path.join(batch_dir, "state.json"), encoding="utf-8", newline="\n"
            ) as handle:
                data = json.load(handle)
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["host"], "box")
            self.assertEqual(rnd["worktree"], "/srv/app-wt/fix1")
            self.assertEqual(rnd["base_sha"], base_sha)


class T7LocalUnchangedTest(unittest.TestCase):
    def test_bl75a_t7_local_unchanged(self):
        from tests.test_worktree import _repo

        with temp_dir(prefix="pl-test-bl75a-t7-") as tmp:
            repo = _repo(tmp)
            (code, _out, _err) = _cap_call(worktree.add, repo, "feat-a", None)
            self.assertEqual(code, 0)
            (code, out, _err) = _cap_call(worktree.listing, repo, None)
            self.assertEqual(code, 0)
            self.assertIn("feat-a", out)
            (code, out, _err) = _cap_call(worktree.remove, repo, "feat-a", None)
            self.assertEqual(code, 0)
            (code, _out, _err) = _cap_call(worktree.add, repo, "feat-b", None)
            self.assertEqual(code, 0)
            batch_dir = os.path.join(repo, "audit", "01-x")
            os.makedirs(batch_dir, exist_ok=True)
            brief = os.path.join(batch_dir, "brief_app_r1.md")
            _write(brief, "# brief\n\nDo it.\n")
            with open(brief, "rb") as handle:
                sha = hashlib.sha1(handle.read()).hexdigest()
            hist_dir = str(_history.state_dir(repo, brief))
            os.makedirs(hist_dir, exist_ok=True)
            _write(
                os.path.join(hist_dir, "history.json"),
                json.dumps([{"result": "ok", "doc_sha1": sha}]) + "\n",
            )
            (code, _out, _err) = _cap_call(put.run, repo, batch_dir, brief, "feat-b", None)
            self.assertEqual(code, 0)
            with open(
                os.path.join(batch_dir, "state.json"), encoding="utf-8", newline="\n"
            ) as handle:
                data = json.load(handle)
            rnd = data["members"]["app"]["rounds"][0]
            self.assertNotIn("host", rnd)

            remote_root = os.path.join(tmp, "remote")
            os.makedirs(remote_root, exist_ok=True)
            _pack(remote_root, "linux")
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                found, found_code = worktree._load_member(remote_root, "app")
            self.assertIsNone(found)
            self.assertEqual(found_code, 2)
            self.assertIn("worktrees on remote hosts come later", err_buf.getvalue())
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                found, found_code = worktree._load_member(
                    remote_root, "app", allow_remote=True
                )
            self.assertEqual(found_code, 0)
            self.assertEqual(found[1], "app")


class T8ScpFailureTest(unittest.TestCase):
    def test_bl75a_t8_scp_failure(self):
        with temp_dir(prefix="pl-test-bl75a-t8-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _pack(root, "linux")
            batch_dir, brief, _sha = _put_files(root)
            fake = _FakeRemote(
                [
                    ("rev-parse --git-dir", ".git\n__PL_RC=0"),
                    ("rev-parse HEAD", "e" * 40 + "\n__PL_RC=0"),
                ]
            )
            with mock.patch("packleader.remote_git._remote", fake), mock.patch(
                "packleader.remote_git._scp", return_value=(1, "denied")
            ), mock.patch("packleader.remote_git.UPLOAD_RETRY_WAIT_S", 0):
                (code, _out, err) = _cap_call(put.run, root, batch_dir, brief, "fix1", "app")
            self.assertEqual(code, 2)
            self.assertIn("denied", err)
            state_path = os.path.join(batch_dir, "state.json")
            if os.path.exists(state_path):
                with open(state_path, encoding="utf-8", newline="\n") as handle:
                    data = json.load(handle)
                rounds = data.get("members", {}).get("app", {}).get("rounds", [])
                self.assertEqual(rounds, [])


if __name__ == "__main__":
    unittest.main()
