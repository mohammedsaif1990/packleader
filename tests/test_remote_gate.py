"""BL-75b2a `pl gate` runs a remote round's gates on the member's host (T1-T7)."""

import contextlib
import io
import os
import unittest
from unittest import mock

from packleader import gate
from packleader import remote_git
from packleader.jobs import JobError
from packleader.pipeline import state
from packleader.product import Host
from tests.support import temp_dir


SHA40 = "abc123" * 6 + "abcd"


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_pack(root, os_name="linux", member_extra="", local_member=False):
    if os_name == "windows":
        member_path = "C:/work/app"
        work_root = "C:/work"
    else:
        member_path = "/srv/app"
        work_root = "/srv"
    pack_dir = os.path.join(root, ".packleader")
    os.makedirs(pack_dir, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[roles.implementer]",
        'agent = "a"',
        "",
        "[hosts.box]",
        'ssh = "box"',
        'os = "%s"' % os_name,
        'work_root = "%s"' % work_root,
        "",
        "[members.app]",
        'role = "api"',
        'base = "main"',
    ]
    if not local_member:
        lines.append('path = "%s"' % member_path)
        lines.append('host = "box"')
    if member_extra:
        lines.append(member_extra)
    lines.extend(
        [
            "",
            "[agents.a]",
            'rw = ["python", "{prompt}"]',
            "",
        ]
    )
    _write(os.path.join(pack_dir, "product.toml"), "\n".join(lines))


def _new_batch(root, name="01-x"):
    batch = os.path.join(root, "audit", name)
    os.makedirs(batch, exist_ok=True)
    return batch


def _add_round(
    batch, member="app", host=None, worktree=None,
    branch="b", base_sha="h",
):
    data = state.load(batch)
    n = state.add_round(
        data,
        member,
        brief="briefs/brief_%s_r1.md" % member,
        brief_sha1="s",
        worktree=batch if worktree is None else worktree,
        branch=branch,
        base_sha=base_sha,
        host=host,
    )
    state.set_step(
        data, member, n, "put",
        dest=".packleader/run/brief_%s_r%d.md" % (member, n),
    )
    state.set_step(
        data, member, n, "implement", job="j-0", outcome="DONE",
    )
    state.save(batch, data)
    return n


def _step(batch, member, n, name):
    data = state.load(batch)
    for rnd in data["members"][member]["rounds"]:
        if rnd["n"] == n:
            return rnd["steps"][name]
    raise AssertionError("no round %s for %s" % (n, member))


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


def _posix_host():
    return Host(
        name="box",
        ssh="box",
        os="linux",
        shell="posix",
        work_root="/srv",
        live_paths=(),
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


class T1PosixGateJobTest(unittest.TestCase):
    def test_bl75b2a_t1_posix_gate_job(self):
        with temp_dir(prefix="pl-test-bl75b2a-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(root, "linux", 'gates = {test = "echo hi"}')
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote(
                [("write-tree", SHA40 + "\n__PL_RC=0")]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            argv = started.call_args[0][1]
            kwargs = started.call_args[1]
            self.assertEqual(argv, ["sh", "-c", "echo hi"])
            self.assertEqual(kwargs.get("cwd"), "/srv/app-wt/fix1")
            self.assertEqual(kwargs.get("host"), "box")
            self.assertEqual(kwargs.get("host_os"), "posix")
            self.assertEqual(kwargs.get("tag"), "gate-test")
            step = _step(batch, "app", 1, "gates")
            self.assertEqual(step["jobs"], {"test": "j-1"})
            self.assertEqual(step["trees"], {"test": SHA40})


class T2WindowsArgvTest(unittest.TestCase):
    def test_bl75b2a_t2_windows_argv(self):
        with temp_dir(prefix="pl-test-bl75b2a-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(root, "windows", 'gates = {test = "echo hi"}')
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="C:/work/app-wt/fix1")
            fake = _FakeRemote(
                [("write-tree", SHA40 + "\n__PL_RC=0")]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            argv = started.call_args[0][1]
            kwargs = started.call_args[1]
            self.assertEqual(
                argv, ["powershell", "-NoProfile", "-Command", "echo hi"]
            )
            self.assertEqual(kwargs.get("host_os"), "windows")
            self.assertEqual(kwargs.get("cwd"), "C:/work/app-wt/fix1")
            self.assertEqual(kwargs.get("host"), "box")
        cmd_host = Host(
            name="cmd",
            ssh="cmd",
            os="windows",
            shell="cmd",
            work_root="C:/work",
            live_paths=(),
        )
        self.assertEqual(
            gate._remote_argv(cmd_host, "echo hi"), ["cmd", "/c", "echo hi"]
        )
        self.assertEqual(
            gate._remote_argv(_posix_host(), "echo hi"),
            ["sh", "-c", "echo hi"],
        )
        self.assertEqual(
            gate._remote_argv(_windows_host(), "echo hi"),
            ["powershell", "-NoProfile", "-Command", "echo hi"],
        )


class T3WorktreeTokenTest(unittest.TestCase):
    def test_bl75b2a_t3_worktree_token(self):
        with temp_dir(prefix="pl-test-bl75b2a-t3a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(
                root, "linux", 'gates = {test = "run {worktree} {branch}"}'
            )
            batch = _new_batch(root)
            _add_round(
                batch, host="box", worktree="/srv/app-wt/fix1",
                branch="fix1",
            )
            fake = _FakeRemote(
                [("write-tree", SHA40 + "\n__PL_RC=0")]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            argv = started.call_args[0][1]
            self.assertEqual(
                argv, ["sh", "-c", "run /srv/app-wt/fix1 fix1"]
            )
        with temp_dir(prefix="pl-test-bl75b2a-t3b-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(
                root, "linux", 'gates = {test = "run {base_sha}"}'
            )
            batch = _new_batch(root)
            _add_round(
                batch, host="box", worktree="/srv/app-wt/fix1", base_sha="",
            )
            fake = _FakeRemote([])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertIn(
                "gate test: command uses {base_sha} "
                "but round 1 of app has no base_sha",
                err,
            )
            self.assertEqual(started.call_count, 0)
            self.assertEqual(fake.texts, [])


class T4GateCwdRootRefusedTest(unittest.TestCase):
    def test_bl75b2a_t4_gate_cwd_root_refused(self):
        with temp_dir(prefix="pl-test-bl75b2a-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(
                root, "linux",
                'gates = {test = "echo hi"}\ngate_cwd = {test = "root"}',
            )
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote([])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertIn(
                "gate_cwd root is not supported for a remote member", err
            )
            self.assertEqual(started.call_count, 0)
            self.assertEqual(fake.texts, [])


class T5HostMismatchTest(unittest.TestCase):
    def test_bl75b2a_t5_host_mismatch(self):
        with temp_dir(prefix="pl-test-bl75b2a-t5a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(
                root, "linux", 'gates = {test = "echo hi"}',
                local_member=True,
            )
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote([])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertIn("but the member is local", err)
            self.assertEqual(started.call_count, 0)
            self.assertEqual(fake.texts, [])
        with temp_dir(prefix="pl-test-bl75b2a-t5b-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(root, "linux", 'gates = {test = "echo hi"}')
            batch = _new_batch(root)
            _add_round(batch, host="other", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote([])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 2)
            self.assertIn("but the member is on box", err)
            self.assertEqual(started.call_count, 0)
            self.assertEqual(fake.texts, [])


class T6TreeFingerprintTest(unittest.TestCase):
    def test_bl75b2a_t6_tree_fingerprint(self):
        host = _posix_host()
        fake = _FakeRemote(
            [("write-tree", SHA40 + "\n__PL_RC=0")]
        )
        with mock.patch("packleader.remote_git._remote", fake):
            self.assertEqual(
                remote_git.tree_fingerprint(host, "/srv/app-wt/fix1"), SHA40
            )
        self.assertTrue(
            any("read-tree HEAD" in text for text in fake.texts)
        )
        self.assertTrue(any("add -A" in text for text in fake.texts))
        self.assertTrue(any("write-tree" in text for text in fake.texts))
        self.assertTrue(any("mktemp" in text for text in fake.texts))
        failed = _FakeRemote([("write-tree", "x\n__PL_RC=1")])
        with mock.patch("packleader.remote_git._remote", failed):
            self.assertIsNone(
                remote_git.tree_fingerprint(host, "/srv/app-wt/fix1")
            )
        with mock.patch(
            "packleader.remote_git._remote",
            side_effect=JobError("boom"),
        ):
            self.assertIsNone(
                remote_git.tree_fingerprint(host, "/srv/app-wt/fix1")
            )
        short = _FakeRemote([("write-tree", "abcdefg\n__PL_RC=0")])
        with mock.patch("packleader.remote_git._remote", short):
            self.assertIsNone(
                remote_git.tree_fingerprint(host, "/srv/app-wt/fix1")
            )
        win_host = _windows_host()
        win_fake = _FakeRemote(
            [("write-tree", SHA40 + "\n__PL_RC=0")]
        )
        with mock.patch("packleader.remote_git._remote", win_fake):
            self.assertEqual(
                remote_git.tree_fingerprint(
                    win_host, "C:/work/app-wt/fix1"
                ),
                SHA40,
            )
        self.assertTrue(
            any("GIT_INDEX_FILE" in text for text in win_fake.texts)
        )


class T7LocalAndFingerprintFailureTest(unittest.TestCase):
    def test_bl75b2a_t7_local_and_fingerprint_failure(self):
        with temp_dir(prefix="pl-test-bl75b2a-t7a-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(
                root, "linux", 'gates = {test = "echo hi"}',
                local_member=True,
            )
            batch = _new_batch(root)
            _add_round(batch)
            with mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            argv = started.call_args[0][1]
            kwargs = started.call_args[1]
            self.assertIn("_gate-run", argv)
            self.assertNotIn("host", kwargs)
        with temp_dir(prefix="pl-test-bl75b2a-t7b-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(root, "linux", 'gates = {test = "echo hi"}')
            batch = _new_batch(root)
            _add_round(batch, host="box", worktree="/srv/app-wt/fix1")
            fake = _FakeRemote([("write-tree", "x\n__PL_RC=1")])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                gate.jobs, "start", return_value="j-1"
            ) as started:
                code, _out, err = _cap_call(
                    gate.start, root, batch, ["test"], member="app"
                )
            self.assertEqual(code, 0, err)
            self.assertEqual(started.call_count, 1)
            step = _step(batch, "app", 1, "gates")
            self.assertEqual(step["jobs"], {"test": "j-1"})
            self.assertNotIn("test", step.get("trees", {}))


if __name__ == "__main__":
    unittest.main()
