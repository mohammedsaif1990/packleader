"""`pl round` gate, verify and commit an implemented round in one call (BL-61)."""

import contextlib
import io
import unittest
from unittest import mock

from packleader import cli
from packleader import round_cmd as round_cmd_mod
from packleader.jobs import JobState
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_commit import _set_verify_ok
from tests.test_verify import _git, _open_round, _run, _write_config


def _gates_config(root, names):
    lines = "".join("%s = \"x\"\n" % name for name in names)
    _write_config(root, verify_extra="[members.app.gates]\n" + lines)


def _fake_start_factory(mapping):
    def _fake_start(root, batch_dir, names, member=None, round_n=None):
        data = state.load(str(batch_dir))
        state.set_step(
            data, member, round_n, "gates",
            jobs={name: mapping[name] for name in names},
        )
        state.save(str(batch_dir), data)
        state.write_tracker(str(batch_dir), data)
        return 0
    return _fake_start


class RoundFullOkTest(unittest.TestCase):
    def test_bl61_t1_full_ok(self):
        with temp_dir(prefix="pl-test-round-t1-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            old_head = _git(ctx["repo"], "rev-parse", "HEAD").strip()
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "do the thing",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("round: gates none", out)
            self.assertIn("verify: ok", out)
            self.assertIn("commit: ok", out)
            new_head = _git(ctx["repo"], "rev-parse", "HEAD").strip()
            self.assertNotEqual(new_head, old_head)
            self.assertEqual(
                out.splitlines()[-1], "round: ok %s" % new_head[:12]
            )


class RoundGatesOkTest(unittest.TestCase):
    def test_bl61_t2_gates_ok(self):
        with temp_dir(prefix="pl-test-round-t2-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fake = _fake_start_factory({"a": "j-a", "b": "j-b"})
            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=fake
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state",
                        return_value=JobState("DONE", 0, ""),
                    ):
                        code, out, err = _run(
                            ["round", ctx["batch"], "-m", "gates ok",
                             "--root", ctx["root"]]
                        )
            self.assertEqual(code, 0, out + err)
            self.assertIn("round: gates ok (2 gates)", out)
            self.assertEqual(
                out.splitlines()[-1],
                "round: ok %s"
                % _git(ctx["repo"], "rev-parse", "HEAD").strip()[:12],
            )


class RoundGateFailTest(unittest.TestCase):
    def test_bl61_t3_gate_fail_reports_all(self):
        with temp_dir(prefix="pl-test-round-t3-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fake = _fake_start_factory({"a": "j-a", "b": "j-b"})

            def _fake_state(root, job_id):
                if job_id == "j-a":
                    return JobState("DONE", 1, "")
                return JobState("DIED", None, "no process")

            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=fake
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state", side_effect=_fake_state
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output",
                            return_value="boom line\n",
                        ):
                            with mock.patch.object(
                                round_cmd_mod.verify, "run",
                                return_value=0,
                            ) as verify_mock:
                                code, out, err = _run(
                                    ["round", ctx["batch"], "-m", "gates fail",
                                     "--root", ctx["root"]]
                                )
            self.assertEqual(code, 1, out + err)
            self.assertIn("round: gate a DONE rc 1", out)
            self.assertIn("round: gate b DIED rc -", out)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at gates (rc 1)"
            )
            self.assertEqual(verify_mock.call_count, 0)


class RoundVerifyStopsTest(unittest.TestCase):
    def test_bl61_t4_verify_stops(self):
        with temp_dir(prefix="pl-test-round-t4-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text=None,
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            old_head = _git(ctx["repo"], "rev-parse", "HEAD").strip()
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "verify fails",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 1, out + err)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at verify (rc 1)"
            )
            self.assertEqual(
                _git(ctx["repo"], "rev-parse", "HEAD").strip(), old_head
            )


class RoundCommitRefusedTest(unittest.TestCase):
    def test_bl61_t5_commit_refused(self):
        with temp_dir(prefix="pl-test-round-t5-") as tmp:
            ctx = _open_round(tmp, brief_text="brief\n", report_text="done\n")
            _set_verify_ok(ctx)
            repo = ctx["repo"]
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _git(repo, "add", "a.py")
            _git(repo, "commit", "-m", "extra")
            (repo / "a.py").write_text(
                "x = 3\n", encoding="utf-8", newline="\n"
            )
            with mock.patch.object(
                round_cmd_mod.verify, "run", return_value=0
            ):
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "late change",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 1, out + err)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at commit (rc 1)"
            )


class RoundNoCommitTest(unittest.TestCase):
    def test_bl61_t6_no_commit(self):
        with temp_dir(prefix="pl-test-round-t6-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            old_head = _git(ctx["repo"], "rev-parse", "HEAD").strip()
            code, out, err = _run(
                ["round", ctx["batch"], "--no-commit",
                 "--root", ctx["root"]]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("round: commit skipped", out)
            self.assertEqual(
                out.splitlines()[-1], "round: ok (not committed)"
            )
            self.assertEqual(
                _git(ctx["repo"], "rev-parse", "HEAD").strip(), old_head
            )


class RoundUsageTest(unittest.TestCase):
    def test_bl61_t7_usage(self):
        with temp_dir(prefix="pl-test-round-t7-") as tmp:
            ctx = _open_round(tmp)
            code, out, err = _run(
                ["round", ctx["batch"], "--root", ctx["root"]]
            )
            self.assertEqual(code, 2)
            self.assertIn("-m is required unless --no-commit", err)
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "x",
                 "--root", ctx["root"], "--poll", "0"]
            )
            self.assertEqual(code, 2)
            self.assertIn("--poll must be > 0", err)
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                with self.assertRaises(SystemExit) as raised:
                    cli.main(["--help"])
            self.assertEqual(raised.exception.code, 0)
            self.assertIn("round", text.getvalue())


class RoundPassesMemberRoundTest(unittest.TestCase):
    def test_bl61_t8_passes_member_round(self):
        with temp_dir(prefix="pl-test-round-t8-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a",))
            fake = _fake_start_factory({"a": "j-a"})
            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=fake
            ) as gate_mock:
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state",
                        return_value=JobState("DONE", 0, ""),
                    ):
                        with mock.patch.object(
                            round_cmd_mod.verify, "run", return_value=0
                        ) as verify_mock:
                            with mock.patch.object(
                                round_cmd_mod.commit, "run", return_value=0
                            ) as commit_mock:
                                code, out, err = _run(
                                    ["round", ctx["batch"], "-m", "msg",
                                     "--root", ctx["root"]]
                                )
            self.assertEqual(code, 0, out + err)
            self.assertEqual(out.splitlines()[-1], "round: ok")
            for mocked in (gate_mock, verify_mock, commit_mock):
                self.assertEqual(mocked.call_count, 1)
                kwargs = mocked.call_args[1]
                self.assertEqual(kwargs.get("member"), "app")
                self.assertEqual(kwargs.get("round_n"), ctx["n"])


if __name__ == "__main__":
    unittest.main()
