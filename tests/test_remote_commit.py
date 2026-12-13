"""BL-75b3 `pl commit` commits a remote round on the member's host (T1-T7)."""

import contextlib
import io
import os
import subprocess
import unittest
from unittest import mock

from packleader import commit as commit_mod
from packleader import remote_git
from packleader.jobs import JobState
from packleader.pipeline import state
from packleader.product import Host
from tests.support import temp_dir


BASE_SHA = "a" * 40
NEW_SHA = "b" * 40
OTHER_SHA = "c" * 40
FP = "d" * 40
OLD_FP = "e" * 40

REMOTE_WT = "/srv/app-wt/fix1"
REMOTE_MSG_PATH = (
    "/srv/app-wt/fix1/.packleader/run/commit_msg_app_r1.txt"
)
WIN_WT = "C:/work/app-wt/fix1"
WIN_MSG_PATH = (
    "C:/work/app-wt/fix1/.packleader/run/commit_msg_app_r1.txt"
)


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


def _set_verify(batch, member, n, outcome="ok", tree=None):
    data = state.load(batch)
    if tree is None:
        state.set_step(data, member, n, "verify", outcome=outcome)
    else:
        state.set_step(
            data, member, n, "verify", outcome=outcome, tree=tree,
        )
    state.save(batch, data)


def _set_gates(batch, member, n, jobs_map, trees=None):
    data = state.load(batch)
    if trees is None:
        state.set_step(data, member, n, "gates", jobs=dict(jobs_map))
    else:
        state.set_step(
            data, member, n, "gates",
            jobs=dict(jobs_map), trees=dict(trees),
        )
    state.save(batch, data)


def _step(batch, member, n, name):
    data = state.load(batch)
    for rnd in data["members"][member]["rounds"]:
        if rnd["n"] == n:
            return rnd["steps"][name]
    raise AssertionError("no round %s for %s" % (n, member))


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


class _RunGitFake:
    """Fake `remote_git.run_git(host, repo, *args)` dispatcher."""

    def __init__(
        self, head_first=BASE_SHA, head_last=NEW_SHA,
        status_first="M src/a.py", status_last="", commit_err=None,
    ):
        self.calls = []
        self.head_first = head_first
        self.head_last = head_last
        self.status_first = status_first
        self.status_last = status_last
        self.commit_err = commit_err
        self._heads = 0
        self._statuses = 0

    def __call__(self, host, repo, *args):
        self.calls.append((host, repo, args))
        if len(args) == 2 and args[0] == "rev-parse" and args[1] == "HEAD":
            self._heads += 1
            if self._heads == 1:
                return (self.head_first, "")
            return (self.head_last, "")
        if len(args) >= 2 and args[-2:] == ("status", "--porcelain"):
            self._statuses += 1
            if self._statuses == 1:
                return (self.status_first, "")
            return (self.status_last, "")
        if args[:1] == ("add",):
            return ("", "")
        if args[:1] == ("commit",):
            if self.commit_err is not None:
                return (None, self.commit_err)
            return ("", "")
        return ("", "")

    def git_args(self):
        return [args for _host, _repo, args in self.calls]


class _UploadFake:
    """Fake `remote_git.upload(host, local, remote_path)` reader."""

    def __init__(self, err=None):
        self.calls = []
        self.contents = {}
        self.err = err

    def __call__(self, host, local, remote_path):
        with open(local, "r", encoding="utf-8", newline="\n") as handle:
            text = handle.read()
        self.calls.append((host, local, remote_path))
        self.contents[local] = text
        return self.err


def _remote_round(
    tmp, member_extra="", verify_outcome="ok", verify_tree=None,
    gates_jobs=None, gates_trees=None, host="box",
    worktree=REMOTE_WT, base_sha=BASE_SHA, os_name="linux",
    local_member=False,
):
    root = os.path.join(tmp, "root")
    os.makedirs(root, exist_ok=True)
    _write_pack(root, os_name, member_extra, local_member)
    batch = _new_batch(root)
    n = _add_round(
        batch, host=host, worktree=worktree, base_sha=base_sha,
    )
    _set_verify(batch, "app", n, outcome=verify_outcome, tree=verify_tree)
    if gates_jobs is not None:
        _set_gates(batch, "app", n, gates_jobs, gates_trees)
    return root, batch, n


def _run_commit(
    root, batch, message, run_fake, fp=FP, jobs_return=None,
    jobs_side_effect=None, upload_err=None,
):
    up_fake = _UploadFake(err=upload_err)
    jobs_mock = mock.Mock()
    if jobs_side_effect is not None:
        jobs_mock.side_effect = jobs_side_effect
    elif jobs_return is not None:
        jobs_mock.return_value = jobs_return
    with mock.patch.object(
        commit_mod.remote_git, "run_git", side_effect=run_fake
    ), mock.patch.object(
        commit_mod.remote_git, "tree_fingerprint", return_value=fp
    ), mock.patch.object(
        commit_mod.remote_git, "upload", side_effect=up_fake
    ), mock.patch.object(commit_mod.jobs, "state", jobs_mock):
        code, out, err = _cap_call(
            commit_mod.run, root, batch, message, member="app"
        )
    return (code, out, err, up_fake, jobs_mock)


class T1RemoteCommitOkTest(unittest.TestCase):
    def test_bl75b3_t1_remote_commit_ok(self):
        with temp_dir(prefix="pl-test-bl75b3-t1-") as tmp:
            root, batch, n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake()
            up_fake = _UploadFake()
            real_isdir = os.path.isdir

            def fake_isdir(path):
                if path == REMOTE_WT:
                    raise AssertionError(
                        "isdir consulted for the remote worktree"
                    )
                return real_isdir(path)

            with mock.patch.object(
                commit_mod.remote_git, "run_git", side_effect=run_fake
            ), mock.patch.object(
                commit_mod.remote_git, "tree_fingerprint", return_value=FP
            ), mock.patch.object(
                commit_mod.remote_git, "upload", side_effect=up_fake
            ), mock.patch.object(
                commit_mod.jobs, "state"
            ) as state_mock, mock.patch(
                "os.path.isdir", side_effect=fake_isdir
            ):
                code, out, err = _cap_call(
                    commit_mod.run, root, batch, "do the thing",
                    member="app",
                )
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertIn(NEW_SHA[:12], out)
            step = _step(batch, "app", n, "commit")
            self.assertEqual(step["sha"], NEW_SHA)
            self.assertIn(("add", "-A"), run_fake.git_args())
            self.assertIn(
                ("commit", "-q", "-F", REMOTE_MSG_PATH),
                run_fake.git_args(),
            )
            self.assertEqual(len(up_fake.calls), 1)
            _host, local, remote_path = up_fake.calls[0]
            self.assertEqual(remote_path, REMOTE_MSG_PATH)
            self.assertEqual(
                up_fake.contents[local], "do the thing\n"
            )
            self.assertEqual(_host.os, _posix_host().os)
            self.assertEqual(state_mock.call_count, 0)


class T2RemoteRefusalsTest(unittest.TestCase):
    def test_bl75b3_t2_remote_refusals(self):
        with temp_dir(prefix="pl-test-bl75b3-t2a-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake(head_first=OTHER_SHA)
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED HEAD moved after put", out)
            self.assertNotIn(("add", "-A"), run_fake.git_args())
        with temp_dir(prefix="pl-test-bl75b3-t2b-") as tmp:
            root, batch, _n = _remote_round(
                tmp, verify_outcome="fail",
            )
            run_fake = _RunGitFake()
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED verify outcome is fail", out)
            self.assertNotIn(("add", "-A"), run_fake.git_args())
        with temp_dir(prefix="pl-test-bl75b3-t2c-") as tmp:
            root, batch, _n = _remote_round(
                tmp, member_extra='gates = {unit = "x"}',
                gates_jobs={"unit": "j-1"},
            )
            run_fake = _RunGitFake()
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake,
                jobs_return=JobState("DONE", 1, ""),
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED gate unit: DONE rc 1", out)
            self.assertNotIn(("add", "-A"), run_fake.git_args())
        with temp_dir(prefix="pl-test-bl75b3-t2d-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=OLD_FP)
            run_fake = _RunGitFake()
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake, fp=FP
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED verify ran on an older tree", out)
            self.assertNotIn(("add", "-A"), run_fake.git_args())
        with temp_dir(prefix="pl-test-bl75b3-t2e-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake(status_first="")
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED nothing to commit", out)
            self.assertNotIn(("add", "-A"), run_fake.git_args())


class T3FingerprintUnreadableTest(unittest.TestCase):
    def test_bl75b3_t3_fingerprint_unreadable(self):
        with temp_dir(prefix="pl-test-bl75b3-t3-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake()
            code, out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake, fp=None
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED tree fingerprint unreadable", out)
            self.assertNotIn(("add", "-A"), run_fake.git_args())


class T4UploadAndCommitFailuresTest(unittest.TestCase):
    def test_bl75b3_t4_upload_and_commit_failures(self):
        with temp_dir(prefix="pl-test-bl75b3-t4a-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake()
            code, out, err, up_fake, _jobs = _run_commit(
                root, batch, "do the thing", run_fake,
                upload_err="scp exited 1",
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL upload message: scp exited 1", out)
            self.assertIn("commit: fail", out)
            self.assertEqual(
                [args for args in run_fake.git_args()
                 if args[:1] == ("commit",)],
                [],
            )
            self.assertEqual(len(up_fake.calls), 1)
            _host, local, _remote = up_fake.calls[0]
            self.assertFalse(os.path.exists(local))
        with temp_dir(prefix="pl-test-bl75b3-t4b-") as tmp:
            root, batch, _n = _remote_round(tmp, verify_tree=FP)
            run_fake = _RunGitFake(commit_err="hook failed")
            code, out, err, up_fake, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL commit: hook failed", out)
            self.assertIn("commit: fail", out)
            self.assertEqual(len(up_fake.calls), 1)
            _host, local, _remote = up_fake.calls[0]
            self.assertFalse(os.path.exists(local))


class T5HostMismatchTest(unittest.TestCase):
    def test_bl75b3_t5_host_mismatch(self):
        with temp_dir(prefix="pl-test-bl75b3-t5a-") as tmp:
            root, batch, _n = _remote_round(
                tmp, verify_tree=FP, local_member=True,
            )
            run_fake = _RunGitFake()
            code, _out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 2, err)
            self.assertIn("but the member is local", err)
            self.assertEqual(run_fake.calls, [])
        with temp_dir(prefix="pl-test-bl75b3-t5b-") as tmp:
            root, batch, _n = _remote_round(
                tmp, verify_tree=FP, host="other",
            )
            run_fake = _RunGitFake()
            code, _out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 2, err)
            self.assertIn("but the member is on box", err)
            self.assertEqual(run_fake.calls, [])
        with temp_dir(prefix="pl-test-bl75b3-t5c-") as tmp:
            root, batch, _n = _remote_round(
                tmp, verify_tree=FP, worktree="",
            )
            run_fake = _RunGitFake()
            code, _out, err, _up, _jobs = _run_commit(
                root, batch, "do the thing", run_fake
            )
            self.assertEqual(code, 2, err)
            self.assertIn("is not set", err)
            self.assertEqual(run_fake.calls, [])


class T6WindowsHostAndNoLockTest(unittest.TestCase):
    def test_bl75b3_t6_windows_host_and_no_lock(self):
        with temp_dir(prefix="pl-test-bl75b3-t6-") as tmp:
            root, batch, n = _remote_round(
                tmp, verify_tree=FP, os_name="windows",
                worktree=WIN_WT,
            )
            run_fake = _RunGitFake()
            up_fake = _UploadFake()
            expected = remote_git.join(
                WIN_WT, ".packleader/run/commit_msg_app_r1.txt"
            )
            self.assertEqual(expected, WIN_MSG_PATH)
            with mock.patch.object(
                commit_mod.remote_git, "run_git", side_effect=run_fake
            ), mock.patch.object(
                commit_mod.remote_git, "tree_fingerprint",
                return_value=FP,
            ), mock.patch.object(
                commit_mod.remote_git, "upload", side_effect=up_fake
            ), mock.patch.object(
                commit_mod.jobs, "state"
            ), mock.patch.object(
                commit_mod.locks, "gate_lock",
                side_effect=AssertionError(
                    "gate_lock must not be called for a remote round"
                ),
            ) as lock_mock:
                code, out, err = _cap_call(
                    commit_mod.run, root, batch, "do the thing",
                    member="app",
                )
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertIn(
                ("commit", "-q", "-F", WIN_MSG_PATH),
                run_fake.git_args(),
            )
            self.assertEqual(len(up_fake.calls), 1)
            _host, _local, remote_path = up_fake.calls[0]
            self.assertEqual(remote_path, WIN_MSG_PATH)
            self.assertEqual(_host.os, _windows_host().os)
            self.assertEqual(lock_mock.call_count, 0)
            step = _step(batch, "app", n, "commit")
            self.assertEqual(step["sha"], NEW_SHA)


def _git_cmd(repo, *args):
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise AssertionError(
            "git %s failed: %s"
            % (
                " ".join(args),
                proc.stderr.decode("utf-8", errors="replace"),
            )
        )
    return proc.stdout.decode("utf-8", errors="replace")


class T7LocalRoundUnchangedTest(unittest.TestCase):
    def test_bl75b3_t7_local_round_unchanged(self):
        with temp_dir(prefix="pl-test-bl75b3-t7-") as tmp:
            root = os.path.join(tmp, "root")
            repo = os.path.join(tmp, "wt")
            os.makedirs(root, exist_ok=True)
            os.makedirs(repo, exist_ok=True)
            _write_pack(root, "linux", "", local_member=True)
            _git_cmd(repo, "init")
            _git_cmd(repo, "config", "core.autocrlf", "false")
            _git_cmd(repo, "config", "user.email", "t7@example.com")
            _git_cmd(repo, "config", "user.name", "T7")
            with open(
                os.path.join(repo, "a.py"), "w",
                encoding="utf-8", newline="\n",
            ) as handle:
                handle.write("x = 1\n")
            _git_cmd(repo, "add", "a.py")
            _git_cmd(repo, "commit", "-m", "base")
            base_sha = _git_cmd(repo, "rev-parse", "HEAD").strip()
            batch = _new_batch(root)
            data = state.load(batch)
            n = state.add_round(
                data, "app", brief="briefs/brief_app_r1.md",
                brief_sha1="s", worktree=repo, branch="wt",
                base_sha=base_sha,
            )
            state.set_step(
                data, "app", n, "put",
                dest=".packleader/run/brief_app_r1.md",
            )
            state.set_step(
                data, "app", n, "implement", job="j-0",
                outcome="DONE",
            )
            state.set_step(data, "app", n, "verify", outcome="ok")
            state.save(batch, data)
            with open(
                os.path.join(repo, "a.py"), "w",
                encoding="utf-8", newline="\n",
            ) as handle:
                handle.write("x = 2\n")
            real_git_bytes = commit_mod._git_bytes
            seen = []

            def spy(repo_arg, *args):
                seen.append(args)
                return real_git_bytes(repo_arg, *args)

            real_lock = commit_mod.locks.gate_lock
            lock_calls = []

            def lock_spy(worktree, *args, **kwargs):
                lock_calls.append(worktree)
                return real_lock(worktree, *args, **kwargs)

            with mock.patch.object(
                commit_mod.remote_git, "run_git"
            ) as run_mock, mock.patch.object(
                commit_mod.remote_git, "upload"
            ) as up_mock, mock.patch.object(
                commit_mod, "_git_bytes", side_effect=spy
            ), mock.patch.object(
                commit_mod.locks, "gate_lock", side_effect=lock_spy
            ):
                code, out, err = _cap_call(
                    commit_mod.run, root, batch, "local fix",
                    member="app",
                )
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertEqual(run_mock.call_count, 0)
            self.assertEqual(up_mock.call_count, 0)
            self.assertIn(("commit", "-q", "-m", "local fix"), seen)
            self.assertNotEqual(lock_calls, [])
            head = _git_cmd(repo, "rev-parse", "HEAD").strip()
            step = _step(batch, "app", n, "commit")
            self.assertEqual(step["sha"], head)


if __name__ == "__main__":
    unittest.main()
