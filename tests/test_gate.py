"""`pl gate` runs a member's gates detached in the round worktree (B5b-1)."""

import contextlib
import io
import os
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import config
from packleader import gate
from packleader import locks
from packleader.pipeline import state
from tests.support import temp_dir


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _write_pack(root, member_extra="", hosts_text="", verify_text=""):
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[roles.implementer]",
        'agent = "a"',
        "",
    ]
    if hosts_text:
        lines.append(hosts_text)
    lines.extend(
        [
            "[members.app]",
            'role = "api"',
            'base = "main"',
        ]
    )
    if member_extra:
        lines.append(member_extra)
    lines.append("")
    lines.extend(
        [
            "[agents.a]",
            'rw = ["python", "{prompt}"]',
            "",
        ]
    )
    if verify_text:
        lines.append(verify_text)
    pack = Path(root) / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    (pack / "product.toml").write_text("\n".join(lines), encoding="utf-8")


_GATES_EXTRA = (
    'gates = {test = "python -m unittest", "lint-x" = "x"}\n'
    'test_cmd = "python -m unittest {tests}"\n'
    'test_globs = ["tests/**"]'
)

_ONE_GATE_EXTRA = (
    'gates = {test = "python -m unittest"}\n'
    'test_cmd = "python -m unittest {tests}"\n'
    'test_globs = ["tests/**"]'
)

_HOSTS_TEXT = (
    "[hosts.h1]\n"
    'ssh = "x"\n'
    'work_root = "/tmp"\n'
    'os = "linux"\n'
)


def _new_batch(root, name="01-x"):
    batch = os.path.join(root, "audit", name)
    os.makedirs(batch, exist_ok=True)
    return batch


def _add_round(batch, member="app", put=True, implemented=True, worktree=None):
    data = state.load(batch)
    n = state.add_round(
        data,
        member,
        brief="briefs/brief_%s_r1.md" % member,
        brief_sha1="s",
        worktree=batch if worktree is None else worktree,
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


def _base_data():
    return {
        "version": "0.0.1",
        "schema": 1,
        "product": "demo",
        "roles": {"implementer": {"agent": "a"}},
        "members": {"app": {"role": "api", "base": "main"}},
        "agents": {"a": {"rw": ["python", "{prompt}"]}},
    }


class B5b1T1ValidTest(unittest.TestCase):
    def test_b5b1_t1_member_and_verify_keys_validate(self):
        data = _base_data()
        data["members"]["app"]["gates"] = {
            "test": "python -m unittest",
            "lint-x": "x",
        }
        data["members"]["app"]["test_cmd"] = "python -m unittest {tests}"
        data["members"]["app"]["test_globs"] = ["tests/**"]
        data["verify"] = {"eol": "lf", "flag_keywords": ["auth"]}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])


class B5b1T2MemberTest(unittest.TestCase):
    def _member_errors(self, **fields):
        data = _base_data()
        data["members"]["app"].update(fields)
        errors, _ = config.validate(data)
        return errors

    def test_b5b1_t2_gates_not_table(self):
        errors = self._member_errors(gates="x")
        self.assertIn("members.app.gates: expected table, got str", errors)

    def test_b5b1_t2_bad_gate_name(self):
        errors = self._member_errors(gates={"Bad Name": "x"})
        self.assertIn("members.app.gates.Bad Name: bad gate name", errors)

    def test_b5b1_t2_long_gate_name(self):
        errors = self._member_errors(gates={"a" * 36: "x"})
        self.assertIn(
            "members.app.gates.%s: bad gate name" % ("a" * 36), errors
        )

    def test_b5b1_t2_empty_gate_command(self):
        errors = self._member_errors(gates={"t": ""})
        self.assertIn(
            "members.app.gates.t: expected non-empty str", errors
        )

    def test_b5b1_t2_test_cmd_without_tests(self):
        errors = self._member_errors(test_cmd="pytest")
        self.assertIn("members.app.test_cmd: must contain {tests} or {test_classes}", errors)

    def test_b5b1_t2_test_cmd_wrong_type(self):
        errors = self._member_errors(test_cmd=1)
        self.assertIn(
            "members.app.test_cmd: expected str, got int", errors
        )

    def test_b5b1_t2_test_globs_empty_item(self):
        errors = self._member_errors(test_globs=[""])
        self.assertIn(
            "members.app.test_globs: expected list of strings", errors
        )


class B5b1T2VerifyTest(unittest.TestCase):
    def _verify_errors(self, verify):
        data = _base_data()
        data["verify"] = verify
        errors, _ = config.validate(data)
        return errors

    def _verify_warnings(self, verify):
        data = _base_data()
        data["verify"] = verify
        _, warnings = config.validate(data)
        return warnings

    def test_b5b1_t2_verify_not_table(self):
        self.assertIn(
            "verify: expected table, got int", self._verify_errors(1)
        )

    def test_b5b1_t2_verify_bad_eol(self):
        self.assertIn(
            "verify.eol: must be one of lf, off",
            self._verify_errors({"eol": "crlf"}),
        )

    def test_b5b1_t2_verify_bad_flag_keywords(self):
        self.assertIn(
            "verify.flag_keywords: expected list of strings",
            self._verify_errors({"flag_keywords": "x"}),
        )

    def test_b5b1_t2_verify_unknown_key_warns(self):
        self.assertIn(
            "unknown key 'verify.other' ignored",
            self._verify_warnings({"other": 1}),
        )


class B5b1T3RefusalsTest(unittest.TestCase):
    def _fresh(self, tmp, member_extra=_ONE_GATE_EXTRA, hosts_text=""):
        root = os.path.join(tmp, "root")
        os.mkdir(root)
        _write_pack(root, member_extra=member_extra, hosts_text=hosts_text)
        return root, _new_batch(root)

    def test_b5b1_t3_no_implement_step_refused(self):
        with temp_dir(prefix="pl-test-b5b1-t3a-") as tmp:
            root, batch = self._fresh(tmp)
            _add_round(batch, implemented=False)
            with mock.patch.object(gate.jobs, "start") as started:
                code, _, err = _run_cli(
                    ["gate", batch, "test", "--root", root]
                )
            self.assertEqual(code, 2)
            self.assertIn("has no implement", err)
            self.assertIn("run pl implement first", err)
            self.assertEqual(started.call_count, 0)

    def test_b5b1_t3_remote_host_refused(self):
        with temp_dir(prefix="pl-test-b5b1-t3b-") as tmp:
            root, batch = self._fresh(
                tmp,
                member_extra=_GATES_EXTRA + '\nhost = "h1"',
                hosts_text=_HOSTS_TEXT,
            )
            _add_round(batch)
            with mock.patch.object(gate.jobs, "start") as started:
                code, _, err = _run_cli(
                    ["gate", batch, "test", "--root", root]
                )
            self.assertEqual(code, 2)
            self.assertIn("is on host h1", err)
            self.assertIn("pl gate runs local members only", err)
            self.assertEqual(started.call_count, 0)

    def test_b5b1_t3_unknown_gate_refused(self):
        with temp_dir(prefix="pl-test-b5b1-t3c-") as tmp:
            root, batch = self._fresh(tmp)
            _add_round(batch)
            with mock.patch.object(gate.jobs, "start") as started:
                code, _, err = _run_cli(
                    ["gate", batch, "nope", "--root", root]
                )
            self.assertEqual(code, 2)
            self.assertIn(
                "unknown gate nope for member app (declared: test)", err
            )
            self.assertEqual(started.call_count, 0)

    def test_b5b1_t3_second_name_unknown_starts_nothing(self):
        with temp_dir(prefix="pl-test-b5b1-t3d-") as tmp:
            root, batch = self._fresh(tmp)
            _add_round(batch)
            with mock.patch.object(gate.jobs, "start") as started:
                code, _, err = _run_cli(
                    ["gate", batch, "test", "nope", "--root", root]
                )
            self.assertEqual(code, 2)
            self.assertIn("unknown gate nope", err)
            self.assertEqual(started.call_count, 0)

    def test_b5b1_t3_missing_worktree_refused(self):
        with temp_dir(prefix="pl-test-b5b1-t3e-") as tmp:
            root, batch = self._fresh(tmp)
            _add_round(batch, worktree=os.path.join(batch, "missing"))
            with mock.patch.object(gate.jobs, "start") as started:
                code, _, err = _run_cli(
                    ["gate", batch, "test", "--root", root]
                )
            self.assertEqual(code, 2)
            self.assertIn("not a directory", err)
            self.assertEqual(started.call_count, 0)


class B5b1T4StartTest(unittest.TestCase):
    def test_b5b1_t4_start_records_and_merges(self):
        with temp_dir(prefix="pl-test-b5b1-t4-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _write_pack(root, member_extra=_GATES_EXTRA)
            batch = _new_batch(root)
            _add_round(batch)
            with mock.patch.object(
                gate.jobs, "start", side_effect=["j1", "j2", "j3"]
            ) as started:
                code, out, _ = _run_cli(
                    ["gate", batch, "test", "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertIn("job=j1 gate=test", out)
            self.assertIn("pl wait j1", out)
            self.assertEqual(
                _step(batch, "app", 1, "gates")["jobs"], {"test": "j1"}
            )
            argv = started.call_args_list[0][0][1]
            self.assertEqual(
                argv[-3:],
                ["_gate-run", os.path.abspath(batch), "python -m unittest"],
            )
            self.assertEqual(
                started.call_args_list[0][1].get("tag"), "gate-test"
            )
            self.assertEqual(
                started.call_args_list[0][1].get("cwd"),
                os.path.abspath(root),
            )
            with mock.patch.object(
                gate.jobs, "start", side_effect=["j2", "j3"]
            ):
                code, out, _ = _run_cli(
                    ["gate", batch, "test", "lint-x", "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertIn("job=j2 gate=test", out)
            self.assertIn("job=j3 gate=lint-x", out)
            self.assertIn("pl wait j2 j3", out)
            self.assertEqual(
                _step(batch, "app", 1, "gates")["jobs"],
                {"test": "j2", "lint-x": "j3"},
            )

    def test_bl59_t5_gate_records_trees_per_gate(self):
        with temp_dir(prefix="pl-test-b5b1-bl59-t5-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _write_pack(root, member_extra=_GATES_EXTRA)
            batch = _new_batch(root)
            _add_round(batch)
            with mock.patch.object(
                gate.jobs, "start", side_effect=["j1", "j2", "j3"]
            ):
                with mock.patch.object(
                    gate.fingerprint, "tree_fingerprint",
                    side_effect=["fp1", "fp2"],
                ):
                    code, out, _ = _run_cli(
                        ["gate", batch, "test", "--root", root]
                    )
                    self.assertEqual(code, 0, out)
                    self.assertEqual(
                        _step(batch, "app", 1, "gates")["trees"],
                        {"test": "fp1"},
                    )
                    code, out, _ = _run_cli(
                        ["gate", batch, "test", "lint-x", "--root", root]
                    )
                    self.assertEqual(code, 0, out)
            self.assertEqual(
                _step(batch, "app", 1, "gates")["trees"],
                {"test": "fp2", "lint-x": "fp2"},
            )
            with mock.patch.object(
                gate.jobs, "start", side_effect=["j4"]
            ):
                with mock.patch.object(
                    gate.fingerprint, "tree_fingerprint",
                    return_value=None,
                ):
                    code, out, _ = _run_cli(
                        ["gate", batch, "lint-x", "--root", root]
                    )
            self.assertEqual(code, 0, out)
            self.assertEqual(
                _step(batch, "app", 1, "gates")["trees"],
                {"test": "fp2"},
            )


class B5b1T5GateRunTest(unittest.TestCase):
    def _shell_command(self):
        argv = [
            sys.executable, "-c",
            "import sys; open('wrote.txt', 'w').write('x'); sys.exit(4)",
        ]
        if os.name == "nt":
            return subprocess.list2cmdline(argv)
        return shlex.join(argv)

    def test_b5b1_t5_gate_run_rc_and_releases_lock(self):
        with temp_dir(prefix="pl-test-b5b1-t5a-") as tmp:
            work = os.path.join(tmp, "wt")
            os.mkdir(work)
            lockdir = os.path.join(tmp, "locks")
            os.mkdir(lockdir)
            with mock.patch.dict(
                os.environ, {"PACKLEADER_LOCK_DIR": lockdir}
            ):
                rc = gate.gate_run(work, self._shell_command())
            self.assertEqual(rc, 4)
            self.assertTrue(os.path.isfile(os.path.join(work, "wrote.txt")))
            self.assertEqual(os.listdir(lockdir), [])

    def test_b5b1_t5_gate_run_lock_busy(self):
        with temp_dir(prefix="pl-test-b5b1-t5b-") as tmp:
            work = os.path.join(tmp, "wt")
            os.mkdir(work)
            err = io.StringIO()
            with mock.patch.object(
                gate.locks, "gate_lock",
                side_effect=locks.LockBusy(
                    "implementer running in this worktree"
                ),
            ):
                with mock.patch.object(gate.subprocess, "run") as run_mock:
                    with contextlib.redirect_stderr(err):
                        rc = gate.gate_run(work, "whatever")
            self.assertEqual(rc, 3)
            self.assertIn("gate lock busy", err.getvalue())
            self.assertEqual(run_mock.call_count, 0)


class B5b1T6HelpTest(unittest.TestCase):
    def test_b5b1_t6_gate_help_lists_options(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["gate", "--help"])
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--member", out.getvalue())
        self.assertIn("--round", out.getvalue())

    def test_b5b1_t6_gate_run_hidden_from_top_help(self):
        code, out, _ = _run_cli([])
        self.assertEqual(code, 0)
        self.assertNotIn("_gate-run", out)


def _success_command():
    argv = [
        sys.executable, "-c",
        "import sys; open('wrote.txt', 'w').write('x'); sys.exit(0)",
    ]
    if os.name == "nt":
        return subprocess.list2cmdline(argv)
    return shlex.join(argv)


class B5b1T7WaitTest(unittest.TestCase):
    def test_b5b1_t7_gate_waits_for_gate_lock(self):
        with temp_dir(prefix="pl-test-b5b1-t7-") as tmp:
            work = os.path.join(tmp, "wt")
            os.mkdir(work)
            lock = mock.Mock()
            with mock.patch.object(
                gate.locks, "gate_lock",
                side_effect=[
                    locks.LockBusy("gate-k held by pid 1"),
                    locks.LockBusy("gate-k held by pid 1"),
                    lock,
                ],
            ):
                with mock.patch.object(gate, "_LOCK_POLL_S", 0):
                    with contextlib.redirect_stderr(io.StringIO()):
                        rc = gate.gate_run(work, _success_command())
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(os.path.join(work, "wrote.txt")))
            self.assertEqual(lock.release.call_count, 1)


class B5b1T8WaitMessageTest(unittest.TestCase):
    def test_b5b1_t8_wait_message_printed_once(self):
        with temp_dir(prefix="pl-test-b5b1-t8-") as tmp:
            work = os.path.join(tmp, "wt")
            os.mkdir(work)
            lock = mock.Mock()
            err = io.StringIO()
            with mock.patch.object(
                gate.locks, "gate_lock",
                side_effect=[
                    locks.LockBusy("gate-k held by pid 1"),
                    locks.LockBusy("gate-k held by pid 1"),
                    lock,
                ],
            ):
                with mock.patch.object(gate, "_LOCK_POLL_S", 0):
                    with contextlib.redirect_stderr(err):
                        rc = gate.gate_run(work, _success_command())
            self.assertEqual(rc, 0)
            self.assertEqual(
                err.getvalue().count(
                    "waiting for gate lock: gate-k held by pid 1"
                ),
                1,
            )


class B5b1T9HiddenTest(unittest.TestCase):
    def test_b5b1_t9_hidden_commands_absent_but_callable(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["--help"])
        self.assertEqual(raised.exception.code, 0)
        text = out.getvalue()
        self.assertNotIn("_gate-run", text)
        self.assertNotIn("_role-run", text)
        self.assertNotIn("==SUPPRESS==", text)
        self.assertIn("gate", text)
        args = cli._build_parser().parse_args(["_gate-run", "w", "c"])
        self.assertEqual(args.command, "_gate-run")


class Bl57T1PlaceholdersTest(unittest.TestCase):
    def test_bl57_t1_placeholders_expand(self):
        with temp_dir(prefix="pl-test-bl57-t1-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            member_extra = (
                'gates = {test = "run {branch} {base_sha} {worktree} {branch}", '
                'plain = "echo ${HOME}"}\n'
                'test_cmd = "python -m unittest {tests}"\n'
                'test_globs = ["tests/**"]'
            )
            _write_pack(root, member_extra=member_extra)
            batch = _new_batch(root)
            _add_round(batch)
            with mock.patch.object(
                gate.jobs, "start", side_effect=["j1", "j2"]
            ) as started:
                code, _, _ = _run_cli(
                    ["gate", batch, "test", "plain", "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertEqual(started.call_count, 2)
            batch_abs = os.path.abspath(batch)
            self.assertEqual(
                started.call_args_list[0][0][1][-3:],
                ["_gate-run", batch_abs, "run b h %s b" % batch_abs],
            )
            self.assertEqual(
                started.call_args_list[1][0][1][-3:],
                ["_gate-run", batch_abs, "echo ${HOME}"],
            )


class Bl57T2MissingValueTest(unittest.TestCase):
    def test_bl57_t2_missing_value_is_an_error(self):
        with temp_dir(prefix="pl-test-bl57-t2-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            member_extra = 'gates = {test = "run {base_sha}", plain = "x"}'
            _write_pack(root, member_extra=member_extra)
            batch = _new_batch(root)
            _add_round(batch)
            data = state.load(batch)
            for rnd in data["members"]["app"]["rounds"]:
                if rnd["n"] == 1:
                    rnd["base_sha"] = ""
            state.save(batch, data)
            with mock.patch.object(gate.jobs, "start") as started:
                code, _, err = _run_cli(
                    ["gate", batch, "plain", "test", "--root", root]
                )
            self.assertEqual(code, 2)
            self.assertIn(
                "gate test: command uses {base_sha} "
                "but round 1 of app has no base_sha",
                err,
            )
            self.assertEqual(started.call_count, 0)


class Bl57T3RootCwdTest(unittest.TestCase):
    def test_bl57_t3_root_cwd_argv(self):
        with temp_dir(prefix="pl-test-bl57-t3-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            member_extra = (
                'gates = {a = "x", b = "y"}\n'
                'gate_cwd = {b = "root"}'
            )
            _write_pack(root, member_extra=member_extra)
            batch = _new_batch(root)
            _add_round(batch)
            with mock.patch.object(
                gate.jobs, "start", side_effect=["j1", "j2"]
            ) as started:
                code, _, _ = _run_cli(
                    ["gate", batch, "a", "b", "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertEqual(started.call_count, 2)
            first_argv = started.call_args_list[0][0][1]
            self.assertEqual(
                first_argv[-3:], ["_gate-run", os.path.abspath(batch), "x"]
            )
            self.assertNotIn("--cwd", first_argv)
            self.assertEqual(
                started.call_args_list[1][0][1][-5:],
                [
                    "_gate-run", "--cwd",
                    os.path.abspath(root), os.path.abspath(batch), "y",
                ],
            )


class Bl57T4GateRunCwdTest(unittest.TestCase):
    def _write_command(self, exit_code):
        argv = [
            sys.executable, "-c",
            "import sys; open('wrote.txt', 'w').write('x'); "
            "sys.exit(%d)" % exit_code,
        ]
        if os.name == "nt":
            return subprocess.list2cmdline(argv)
        return shlex.join(argv)

    def test_bl57_t4_gate_run_cwd(self):
        with temp_dir(prefix="pl-test-bl57-t4-") as tmp:
            work = os.path.join(tmp, "work")
            os.mkdir(work)
            other = os.path.join(tmp, "other")
            os.mkdir(other)
            lockdir = os.path.join(tmp, "locks")
            os.mkdir(lockdir)
            with mock.patch.dict(
                os.environ, {"PACKLEADER_LOCK_DIR": lockdir}
            ):
                rc = gate.gate_run(work, self._write_command(4), cwd=other)
            self.assertEqual(rc, 4)
            self.assertTrue(
                os.path.isfile(os.path.join(other, "wrote.txt"))
            )
            self.assertFalse(
                os.path.isfile(os.path.join(work, "wrote.txt"))
            )
            self.assertEqual(os.listdir(lockdir), [])
            with mock.patch.dict(
                os.environ, {"PACKLEADER_LOCK_DIR": lockdir}
            ):
                rc = gate.gate_run(work, self._write_command(0))
            self.assertEqual(rc, 0)
            self.assertTrue(
                os.path.isfile(os.path.join(work, "wrote.txt"))
            )


if __name__ == "__main__":
    unittest.main()
