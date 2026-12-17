"""BL-136a: a DONE round with a changed Python file that does not compile fails."""

import os
import subprocess
import unittest
from unittest import mock

from packleader import implement
from packleader.agents.fallback import Attempt, RoleResult
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_implement import _fresh_put, _run_cli, _step
from tests.test_judge_run import _git, needs_git

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


DONE_RES = RoleResult(
    "DONE", "muse", "m", "done by muse",
    (Attempt("muse", "m", "done", "j-2"),),
)


def _write_bytes(path, text):
    with open(path, "wb") as handle:
        handle.write(text.encode())


def _repo(tmp, files):
    wt = os.path.join(tmp, "wt")
    os.mkdir(wt)
    for name, text in files.items():
        _write_bytes(os.path.join(wt, name), text)
    _git("init", "-q", cwd=wt)
    _git("config", "core.autocrlf", "false", cwd=wt)
    _git("-c", "core.autocrlf=false", "add", ".", cwd=wt)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", "commit", "-q", "-m", "init", cwd=wt)
    batch = os.path.join(tmp, "root", "audit", "01-x")
    data = state.load(batch)
    for rnd in data["members"]["app"]["rounds"]:
        if rnd["n"] == 1:
            rnd["worktree"] = wt
    state.save(batch, data)
    return wt


def _head(wt):
    proc = subprocess.run(
        ["git", "-C", wt, "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    return proc.stdout.decode().strip()


def _set_base(batch, sha):
    data = state.load(batch)
    for rnd in data["members"]["app"]["rounds"]:
        if rnd["n"] == 1:
            rnd["base_sha"] = sha
    state.save(batch, data)


def _start(batch, root):
    with mock.patch.object(implement.jobs, "start", return_value="j-1"):
        code, _, _ = _run_cli(["implement", batch, "--root", root])
    assert code == 0


def _role_run(batch, root):
    with mock.patch.object(
        implement.fallback, "run_role", return_value=DONE_RES
    ):
        return _run_cli(["_role-run", batch, "app", "1", "--root", root])


@needs_git
class CompileCheckTest(unittest.TestCase):
    def test_bl136a_t1_broken_tracked_file_fails(self):
        with temp_dir(prefix="pl-test-bl136a-t1-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            _write_bytes(os.path.join(wt, "ok.py"), "def f(:\n    pass\n")
            code, out, _ = _role_run(batch, root)
            self.assertEqual(code, 1)
            self.assertIn("ok.py:1:", out)
            self.assertIn(
                "FAILED compile check: "
                "1 changed Python file(s) do not compile",
                out,
            )
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "FAILED")

    def test_bl136a_t2_broken_new_file_fails(self):
        with temp_dir(prefix="pl-test-bl136a-t2-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            _write_bytes(os.path.join(wt, "new.py"), "if True:\nprint(1)\n")
            code, out, _ = _role_run(batch, root)
            self.assertEqual(code, 1)
            self.assertIn("new.py:2:", out)
            self.assertIn(
                "FAILED compile check: "
                "1 changed Python file(s) do not compile",
                out,
            )
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "FAILED")

    def test_bl136a_t3_valid_files_pass(self):
        with temp_dir(prefix="pl-test-bl136a-t3-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            _write_bytes(os.path.join(wt, "ok.py"), "x = 2\n")
            _write_bytes(os.path.join(wt, "notes.txt"), "def f(:\n")
            _write_bytes(os.path.join(wt, "good.py"), "y = 1\n")
            code, out, _ = _role_run(batch, root)
            self.assertEqual(code, 0)
            self.assertIn("DONE", out)
            self.assertNotIn("compile check", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "DONE")

    def test_bl136a_t4_deleted_file_passes(self):
        with temp_dir(prefix="pl-test-bl136a-t4-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            os.remove(os.path.join(wt, "ok.py"))
            code, out, _ = _role_run(batch, root)
            self.assertEqual(code, 0)
            self.assertIn("DONE", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "DONE")

    def test_bl136a_t5_committed_breakage_fails(self):
        with temp_dir(prefix="pl-test-bl136a-t5-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            _write_bytes(os.path.join(wt, "ok.py"), "def f(:\n")
            _git("add", "ok.py", cwd=wt)
            _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "break", cwd=wt)
            code, out, _ = _role_run(batch, root)
            self.assertEqual(code, 1)
            self.assertIn("ok.py:1:", out)
            self.assertIn(
                "FAILED compile check: "
                "1 changed Python file(s) do not compile",
                out,
            )
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "FAILED")


if __name__ == "__main__":
    unittest.main()
