"""BL-75b1 `pl implement` runs the agent on the member's remote host (T1-T8)."""

import contextlib
import io
import os
import unittest
from unittest import mock

from packleader import implement
from packleader import remote_git
from packleader.agents import fallback
from packleader.agents import template
from packleader.agents.fallback import Attempt, RoleResult
from packleader.agents.template import RunResult
from packleader.jobs import JobError
from packleader.pipeline import state
from packleader.product import Host
from tests.support import temp_dir


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _pack(tmp, os_name="linux"):
    if os_name == "windows":
        member_path = "C:/work/app"
        work_root = "C:/work"
    else:
        member_path = "/srv/app"
        work_root = "/srv"
    root = os.path.join(tmp, "root")
    os.makedirs(root, exist_ok=True)
    pack_dir = os.path.join(root, ".packleader")
    os.makedirs(pack_dir, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[hosts.box]",
        'ssh = "box"',
        'os = "%s"' % os_name,
        'work_root = "%s"' % work_root,
        "",
        "[roles.implementer]",
        'agent = "a"',
        "",
        "[members.app]",
        'role = "api"',
        'base = "main"',
        'path = "%s"' % member_path,
        'host = "box"',
        "",
        "[members.loc]",
        'role = "api"',
        'base = "main"',
        "",
        "[agents.a]",
        'rw = ["python", "{prompt}"]',
        "",
    ]
    _write(os.path.join(pack_dir, "product.toml"), "\n".join(lines))
    return root


def _host(os_name="linux"):
    if os_name == "windows":
        return Host(
            name="box",
            ssh="box",
            os="windows",
            shell="powershell",
            work_root="C:/work",
            live_paths=(),
        )
    return Host(
        name="box",
        ssh="box",
        os="linux",
        shell="posix",
        work_root="/srv",
        live_paths=(),
    )


def _tpl(**overrides):
    fields = {
        "name": "claude",
        "rw": ("claude", "-p", "{prompt}"),
        "ro": None,
        "model": "m",
        "effort": "e",
        "env": (),
        "status": "stable",
        "fallback_patterns": (),
        "timeout_s": 60,
    }
    fields.update(overrides)
    return template.AgentTemplate(**fields)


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


def _batch(root, member="app", host=None, worktree=None, name="01-x"):
    batch = os.path.join(root, "audit", name)
    os.makedirs(batch, exist_ok=True)
    data = state.load(batch)
    n = state.add_round(
        data,
        member,
        brief="briefs/brief_%s_r1.md" % member,
        brief_sha1="s",
        worktree=worktree if worktree is not None else batch,
        branch="b",
        base_sha="h",
        host=host,
    )
    state.set_step(
        data, member, n, "put",
        dest=".packleader/run/brief_%s_r%d.md" % (member, n),
    )
    state.save(batch, data)
    return batch, n


def _step(batch, member, n, name):
    data = state.load(batch)
    for rnd in data["members"][member]["rounds"]:
        if rnd["n"] == n:
            return rnd["steps"][name]
    raise AssertionError("no round %s for %s" % (n, member))


class T1PosixHostTest(unittest.TestCase):
    def test_bl75b1_t1_run_agent_posix_host(self):
        with temp_dir(prefix="pl-test-bl75b1-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            tpl = _tpl()
            host = _host("linux")
            fake = _FakeRemote(
                [("command -v", "claude is present\n__PL_RC=0")]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                template.jobs, "start", return_value="j-1"
            ) as started:
                job_id = template.run_agent(
                    root, tpl, "rw", workdir="/srv/app-wt/fix1",
                    prompt="p", model="m", effort="e",
                    tag="implementer", host=host,
                )
            self.assertEqual(job_id, "j-1")
            self.assertEqual(started.call_count, 1)
            argv = started.call_args[0][1]
            kwargs = started.call_args[1]
            self.assertEqual(argv[0], "claude")
            self.assertEqual(kwargs.get("cwd"), "/srv/app-wt/fix1")
            self.assertEqual(kwargs.get("host"), "box")
            self.assertEqual(kwargs.get("host_os"), "posix")
            self.assertNotIn("env", kwargs)
            self.assertNotIn("host_dir", kwargs)
            self.assertTrue(
                any("command -v" in text for text in fake.texts)
            )


class T2WindowsHostTest(unittest.TestCase):
    def test_bl75b1_t2_windows_host_verbatim_workdir(self):
        with temp_dir(prefix="pl-test-bl75b1-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            tpl = _tpl()
            host = _host("windows")
            fake = _FakeRemote([("Get-Command", "__PL_RC=0")])

            def _boom(*args, **kwargs):
                raise AssertionError("abspath must not be called")

            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                template.jobs, "start", return_value="j-1"
            ) as started, mock.patch(
                "os.path.abspath", side_effect=_boom
            ):
                job_id = template.run_agent(
                    root, tpl, "rw", workdir="C:/work/app-wt/fix1",
                    prompt="p", model="m", effort="e",
                    tag="implementer", host=host,
                )
            self.assertEqual(job_id, "j-1")
            self.assertEqual(started.call_count, 1)
            kwargs = started.call_args[1]
            self.assertEqual(kwargs.get("cwd"), "C:/work/app-wt/fix1")
            self.assertEqual(kwargs.get("host"), "box")
            self.assertEqual(kwargs.get("host_os"), "windows")
            self.assertNotIn("env", kwargs)
            self.assertTrue(
                any("Get-Command" in text for text in fake.texts)
            )


class T3EnvRefusedTest(unittest.TestCase):
    def test_bl75b1_t3_env_refused(self):
        with temp_dir(prefix="pl-test-bl75b1-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            tpl = _tpl(env=(("A", "x"),))
            host = _host("linux")
            fake = _FakeRemote([])
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                template.jobs, "start", return_value="j-1"
            ) as started:
                with self.assertRaises(template.AgentError) as raised:
                    template.run_agent(
                        root, tpl, "rw", workdir="/srv/app-wt/fix1",
                        prompt="p", model="m", effort="e",
                        tag="implementer", host=host,
                    )
            self.assertIn("sets env", str(raised.exception))
            self.assertEqual(started.call_count, 0)
            self.assertEqual(fake.texts, [])


class T4ExeMissingTest(unittest.TestCase):
    def test_bl75b1_t4_exe_missing(self):
        with temp_dir(prefix="pl-test-bl75b1-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            tpl = _tpl()
            host = _host("linux")
            fake = _FakeRemote(
                [("command -v", "not found\n__PL_RC=1")]
            )
            with mock.patch(
                "packleader.remote_git._remote", fake
            ), mock.patch.object(
                template.jobs, "start", return_value="j-1"
            ) as started:
                with self.assertRaises(template.AgentError) as raised:
                    template.run_agent(
                        root, tpl, "rw", workdir="/srv/app-wt/fix1",
                        prompt="p", model="m", effort="e",
                        tag="implementer", host=host,
                    )
            self.assertIn("not found on host box", str(raised.exception))
            self.assertEqual(started.call_count, 0)
            with mock.patch(
                "packleader.remote_git._remote",
                side_effect=JobError("boom"),
            ):
                found, message = remote_git.which(host, "claude")
            self.assertFalse(found)
            self.assertEqual(message, "boom")


class T5RunRolePassesHostTest(unittest.TestCase):
    def _data(self):
        return {
            "roles": {"implementer": {"agent": "a"}},
            "agents": {
                "a": {
                    "rw": ["x", "{prompt}"],
                    "model": "",
                    "effort": "",
                }
            },
        }

    def test_bl75b1_t5_run_role_passes_host(self):
        with temp_dir(prefix="pl-test-bl75b1-t5-") as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(root, exist_ok=True)
            host = _host("linux")
            done = RunResult("j-1", "DONE", 0, 0.0, False)
            with mock.patch.object(
                fallback.template, "run_and_wait", return_value=done
            ) as raw, mock.patch.object(
                fallback.jobs, "output", return_value=""
            ):
                fallback.run_role(
                    root, self._data(), "implementer", "rw",
                    workdir="/w", prompt="p", tag="t", host=host,
                )
            self.assertEqual(raw.call_args[1].get("host"), host)
            with mock.patch.object(
                fallback.template, "run_and_wait", return_value=done
            ) as raw, mock.patch.object(
                fallback.jobs, "output", return_value=""
            ):
                fallback.run_role(
                    root, self._data(), "implementer", "rw",
                    workdir="/w", prompt="p", tag="t",
                )
            self.assertNotIn("host", raw.call_args[1])


class T6RoleRunRemoteRoundTest(unittest.TestCase):
    def test_bl75b1_t6_role_run_remote_round(self):
        with temp_dir(prefix="pl-test-bl75b1-t6-") as tmp:
            root = _pack(tmp, "linux")
            batch, n = _batch(
                root, member="app", host="box",
                worktree="/srv/app-wt/fix1",
            )
            done = RoleResult(
                "DONE", "a", "m", "done by a",
                (Attempt("a", "m", "done", "j-2"),),
            )
            with mock.patch.object(
                implement.fallback, "run_role", return_value=done
            ) as run_role:
                code, _out, _err = _cap_call(
                    implement.role_run, root, batch, "app", n
                )
            self.assertEqual(code, 0)
            self.assertEqual(run_role.call_count, 1)
            kwargs = run_role.call_args[1]
            self.assertEqual(kwargs.get("workdir"), "/srv/app-wt/fix1")
            self.assertEqual(kwargs.get("host").name, "box")
            self.assertEqual(
                _step(batch, "app", n, "implement")["outcome"], "DONE"
            )


class T7RoleRunHostMismatchTest(unittest.TestCase):
    def test_bl75b1_t7_role_run_host_mismatch(self):
        with temp_dir(prefix="pl-test-bl75b1-t7-") as tmp:
            root = _pack(tmp, "linux")
            batch, n = _batch(
                root, member="loc", host="box",
                worktree="/srv/app-wt/fix1", name="01-local",
            )
            with mock.patch.object(
                implement.fallback, "run_role"
            ) as run_role:
                code, _out, err = _cap_call(
                    implement.role_run, root, batch, "loc", n
                )
            self.assertEqual(code, 2)
            self.assertIn("but the member is local", err)
            run_role.assert_not_called()
            batch2, m = _batch(
                root, member="app", host="other",
                worktree="/srv/app-wt/fix1", name="01-other",
            )
            with mock.patch.object(
                implement.fallback, "run_role"
            ) as run_role:
                code, _out, err = _cap_call(
                    implement.role_run, root, batch2, "app", m
                )
            self.assertEqual(code, 2)
            self.assertIn("but the member is on box", err)
            run_role.assert_not_called()


class T8LocalUnchangedTest(unittest.TestCase):
    def test_bl75b1_t8_local_unchanged(self):
        with temp_dir(prefix="pl-test-bl75b1-t8-") as tmp:
            root = _pack(tmp, "linux")
            batch, n = _batch(root, member="app")
            done = RoleResult(
                "DONE", "a", "m", "done by a",
                (Attempt("a", "m", "done", "j-2"),),
            )
            with mock.patch.object(
                implement.fallback, "run_role", return_value=done
            ) as run_role:
                code, _out, _err = _cap_call(
                    implement.role_run, root, batch, "app", n
                )
            self.assertEqual(code, 0)
            self.assertNotIn("host", run_role.call_args[1])
            tpl = _tpl()
            with mock.patch.object(
                template.jobs, "start", return_value="j-1"
            ) as started, mock.patch.object(
                template.shutil, "which", return_value="/bin/x"
            ):
                job_id = template.run_agent(
                    root, tpl, "rw", workdir="rel/wt",
                    prompt="p", model="m", effort="e",
                    tag="t", host=None,
                )
            self.assertEqual(job_id, "j-1")
            argv = started.call_args[0][1]
            kwargs = started.call_args[1]
            self.assertNotIn("host", kwargs)
            self.assertEqual(argv[0], "/bin/x")
            self.assertEqual(kwargs.get("cwd"), os.path.abspath("rel/wt"))


if __name__ == "__main__":
    unittest.main()
