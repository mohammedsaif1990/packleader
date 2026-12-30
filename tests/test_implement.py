"""`pl implement` runs the implementer role detached, with fallback (B5a-4)."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import implement
from packleader import jobs
from packleader import status as _status
from packleader.agents.fallback import Attempt, RoleResult
from packleader.pipeline import state
from tests.support import temp_dir

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _write_pack(root, implementer=True):
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
    ]
    if implementer:
        lines.extend(['[roles.implementer]', 'agent = "a"', ""])
    lines.extend(
        [
            "[members.app]",
            'role = "api"',
            'base = "main"',
            "",
            "[agents.a]",
            'rw = ["python", "{prompt}"]',
            "",
        ]
    )
    pack = Path(root) / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    (pack / "product.toml").write_text("\n".join(lines), encoding="utf-8")


def _new_batch(root, name="01-x"):
    batch = os.path.join(root, "audit", name)
    os.makedirs(batch, exist_ok=True)
    return batch


def _add_round(batch, member="app", put=True, implemented=False):
    data = state.load(batch)
    n = state.add_round(
        data,
        member,
        brief="briefs/brief_%s_r1.md" % member,
        brief_sha1="s",
        worktree=batch,
        branch="b",
        base_sha="h",
    )
    if put:
        state.set_step(
            data, member, n, "put",
            dest=".packleader/run/brief_%s_r%d.md" % (member, n),
        )
    if implemented:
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


def _fresh_put(tmp):
    root = os.path.join(tmp, "root")
    os.mkdir(root)
    _write_pack(root)
    batch = _new_batch(root)
    _add_round(batch)
    return root, batch


class B5a4T1NoPutTest(unittest.TestCase):
    def test_b5a4_t1_round_without_put_refused(self):
        with temp_dir(prefix="pl-test-b5a4-t1a-") as tmp:
            root, batch = _fresh_put(tmp)
            data = state.load(batch)
            data["members"]["app"]["rounds"][0]["steps"] = {}
            state.save(batch, data)
            code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("has no put", err)


class B5a4T1AlreadyTest(unittest.TestCase):
    def test_b5a4_t1_round_with_implement_refused(self):
        with temp_dir(prefix="pl-test-b5a4-t1b-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _write_pack(root)
            batch = _new_batch(root)
            _add_round(batch, implemented=True)
            code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("already implemented", err)


class B5a4T1RoleTest(unittest.TestCase):
    def test_b5a4_t1_missing_implementer_role_refused(self):
        with temp_dir(prefix="pl-test-b5a4-t1c-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _write_pack(root, implementer=False)
            batch = _new_batch(root)
            _add_round(batch)
            code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("roles.implementer is not set", err)


class B5a4T1MembersTest(unittest.TestCase):
    def test_b5a4_t1_member_selection_errors(self):
        with temp_dir(prefix="pl-test-b5a4-t1d-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _write_pack(root)
            batch = os.path.join(root, "audit", "01-x")
            code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("no rounds in", err)
            self.assertIn("run pl put first", err)
        with temp_dir(prefix="pl-test-b5a4-t1e-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _write_pack(root)
            batch = _new_batch(root)
            _add_round(batch, member="app")
            _add_round(batch, member="web")
            code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("--member is required", err)
            self.assertIn("(members in this batch: app, web)", err)
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--member", "nope"]
            )
            self.assertEqual(code, 2)
            self.assertIn("no rounds for member nope", err)


class B5a4T2StartTest(unittest.TestCase):
    def test_b5a4_t2_start_writes_job_and_step(self):
        with temp_dir(prefix="pl-test-b5a4-t2-") as tmp:
            root, batch = _fresh_put(tmp)
            with mock.patch.object(
                implement.jobs, "start", return_value="j-1"
            ) as started:
                code, out, _ = _run_cli(
                    ["implement", batch, "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertIn("job=j-1", out)
            self.assertIn("implementing round 1 of app", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["job"], "j-1")
            self.assertEqual(step["outcome"], "RUNNING")
            self.assertEqual(started.call_count, 1)
            self.assertEqual(started.call_args[1].get("tag"), "implement")
            argv = started.call_args[0][1]
            self.assertIn("_role-run", argv)
            self.assertIn("1", argv)
            self.assertIn("app", argv)


class B5a4T3RoleRunTest(unittest.TestCase):
    def test_b5a4_t3_role_run_done_and_failed(self):
        with temp_dir(prefix="pl-test-b5a4-t3-") as tmp:
            root, batch = _fresh_put(tmp)
            with mock.patch.object(
                implement.jobs, "start", return_value="j-1"
            ):
                code, _, _ = _run_cli(
                    ["implement", batch, "--root", root]
                )
            self.assertEqual(code, 0)
            done = RoleResult(
                "DONE", "muse", "m", "done by muse",
                (Attempt("muse", "m", "done", "j-2"),),
            )
            with mock.patch.object(
                implement.fallback, "run_role", return_value=done
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertIn("DONE", out)
            self.assertIn("done by muse", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "DONE")
            self.assertEqual(step["agent"], "muse")
            self.assertEqual(step["model"], "m")
            self.assertEqual(step["job"], "j-1")
            self.assertEqual(
                step["attempts"],
                [
                    {
                        "agent": "muse",
                        "model": "m",
                        "verdict": "done",
                        "job": "j-2",
                    }
                ],
            )
            failed = RoleResult(
                "FAILED", "muse", "m", "muse failed",
                (Attempt("muse", "m", "failed", "j-3"),),
            )
            with mock.patch.object(
                implement.fallback, "run_role", return_value=failed
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 1)
            self.assertIn("FAILED", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "FAILED")
            self.assertEqual(step["job"], "j-1")


class B5a4T4ExceptionTest(unittest.TestCase):
    def test_b5a4_t4_role_run_exception_records_failed(self):
        with temp_dir(prefix="pl-test-b5a4-t4-") as tmp:
            root, batch = _fresh_put(tmp)
            with mock.patch.object(
                implement.jobs, "start", return_value="j-1"
            ):
                code, _, _ = _run_cli(
                    ["implement", batch, "--root", root]
                )
            self.assertEqual(code, 0)
            with mock.patch.object(
                implement.fallback, "run_role",
                side_effect=jobs.JobError("boom"),
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 1)
            self.assertIn("FAILED", out)
            self.assertIn("boom", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "FAILED")
            self.assertEqual(step["detail"], "boom")
            self.assertEqual(step["attempts"], [])
            self.assertEqual(step["job"], "j-1")


class B5a4T5StatusTest(unittest.TestCase):
    def test_b5a4_t5_status_rounds_present_and_absent(self):
        with temp_dir(prefix="pl-test-b5a4-t5a-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            batch = _new_batch(root, "01-x")
            data = state.load(batch)
            state.add_round(
                data, "app", brief="b", brief_sha1="s",
                worktree=batch, branch="b", base_sha="h",
            )
            state.set_step(
                data, "app", 1, "put",
                dest=".packleader/run/brief_app_r1.md",
            )
            state.set_step(
                data, "app", 1, "implement",
                job="j-1", outcome="DONE",
            )
            state.save(batch, data)
            found = _status.collect(root, peek=True)
            self.assertEqual(
                found["rounds"],
                [
                    {
                        "batch": "01-x",
                        "member": "app",
                        "round": 1,
                        "step": "implement",
                        "outcome": "DONE",
                    }
                ],
            )
            text = _status.render(found)
            self.assertIn("Rounds:", text)
            self.assertIn("  01-x app r1 implement DONE", text)
            rounds_at = text.index("Rounds:")
            self.assertGreater(text.index("Ongoing:"), -1)
            self.assertLess(text.index("Ongoing:"), rounds_at)
            self.assertNotIn("Left:", text)
        with temp_dir(prefix="pl-test-b5a4-t5b-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            found = _status.collect(root, peek=True)
            self.assertEqual(found["rounds"], [])
            text = _status.render(found)
            self.assertNotIn("Rounds:", text)


class B5a4T6ArgvTest(unittest.TestCase):
    def test_b5a4_t6_argv_release_vs_source(self):
        with temp_dir(prefix="pl-test-b5a4-t6a-") as tmp:
            root, batch = _fresh_put(tmp)
            with mock.patch.object(
                implement.jobs, "start", return_value="j-9"
            ) as started, mock.patch.object(
                implement.install_check, "status", return_value="release"
            ), mock.patch.object(
                implement.install_check.shutil, "which", return_value="C:/bin/pl.exe"
            ):
                code, _, _ = _run_cli(
                    ["implement", batch, "--root", root]
                )
            self.assertEqual(code, 0)
            argv = started.call_args[0][1]
            self.assertEqual(argv[0], "C:/bin/pl.exe")
            self.assertIn("_role-run", argv)
        with temp_dir(prefix="pl-test-b5a4-t6b-") as tmp:
            root, batch = _fresh_put(tmp)
            with mock.patch.object(
                implement.jobs, "start", return_value="j-9"
            ) as started, mock.patch.object(
                implement.install_check, "status", return_value="source"
            ):
                code, _, _ = _run_cli(
                    ["implement", batch, "--root", root, "--round", "1"]
                )
            self.assertEqual(code, 0)
            argv = started.call_args[0][1]
            self.assertEqual(
                argv[:4], [sys.executable, "-m", "packleader", "_role-run"]
            )


if __name__ == "__main__":
    unittest.main()
