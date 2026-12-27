"""BL-160: `pl implement --accept` keeps the checked work of a FAILED try."""

import os
import types
import unittest
from unittest import mock

from packleader import implement
from packleader.pipeline import rounds, state
from tests.support import temp_dir
from tests.test_bl136a import _head, _repo, _set_base, _start
from tests.test_bl136c import DIED_RES, _write_report
from tests.test_implement import _fresh_put, _run_cli, _step
from tests.test_judge_run import needs_git

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


def _failed(tmp, detail="muse failed (state DIED, rc None); report written"):
    root, batch = _fresh_put(tmp)
    wt = _repo(tmp, {"ok.py": "x = 1\n"})
    _set_base(batch, _head(wt))
    data = state.load(batch)
    state.set_step(
        data, "app", 1, "implement",
        outcome="FAILED", job="j-1", detail=detail,
    )
    state.save(batch, data)
    return (root, batch, wt)


def _write_ok(wt, text):
    with open(os.path.join(wt, "ok.py"), "wb") as handle:
        handle.write(text.encode())


@needs_git
class AcceptTest(unittest.TestCase):
    def test_bl160_t1_accept_keeps_checked_work(self):
        with temp_dir(prefix="pl-test-bl160-t1-") as tmp:
            root, batch, wt = _failed(tmp)
            _write_report(wt, "done\n")
            _write_ok(wt, "x = 2\n")
            code, out, _ = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 0)
            self.assertIn(
                "accepted round 1 of app: the implement step is DONE",
                out,
            )
            self.assertIn("next: pl round", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "DONE")
            self.assertTrue(step["accepted"])
            self.assertEqual(step["job"], "j-1")
            self.assertTrue(
                step["detail"].startswith(
                    "accepted after FAILED: muse failed"
                )
            )
            data = state.load(batch)
            for rnd in data["members"]["app"]["rounds"]:
                if rnd["n"] == 1:
                    self.assertIsNone(
                        rounds.implement_refusal(
                            rnd.get("steps", {}), 1, "app"
                        )
                    )

    def test_bl160_t2_no_report_refused(self):
        with temp_dir(prefix="pl-test-bl160-t2-") as tmp:
            root, batch, wt = _failed(tmp)
            _write_ok(wt, "x = 2\n")
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "no implementer report at "
                ".packleader/run/report_app_r1.md",
                err,
            )
            self.assertEqual(
                _step(batch, "app", 1, "implement")["outcome"],
                "FAILED",
            )

    def test_bl160_t3_no_changed_files_refused(self):
        with temp_dir(prefix="pl-test-bl160-t3-") as tmp:
            root, batch, wt = _failed(tmp)
            _write_report(wt, "done\n")
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "has no changed files besides the report", err,
            )
            self.assertEqual(
                _step(batch, "app", 1, "implement")["outcome"],
                "FAILED",
            )

    def test_bl160_t4_broken_python_refused(self):
        with temp_dir(prefix="pl-test-bl160-t4-") as tmp:
            root, batch, wt = _failed(tmp)
            _write_report(wt, "done\n")
            with open(os.path.join(wt, "bad.py"), "wb") as handle:
                handle.write(b"def f(:\n")
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "1 changed Python file(s) do not compile", err,
            )
            self.assertIn("bad.py:1:", err)
            self.assertEqual(
                _step(batch, "app", 1, "implement")["outcome"],
                "FAILED",
            )

    def test_bl160_t5_not_failed_refused(self):
        with temp_dir(prefix="pl-test-bl160-t5-") as tmp:
            root, batch, wt = _failed(tmp)
            data = state.load(batch)
            state.set_step(
                data, "app", 1, "implement",
                outcome="DONE", job="j-1",
            )
            state.save(batch, data)
            code, out, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 0)
            self.assertIn(
                "the implement step is already DONE; "
                "nothing to accept",
                out,
            )
            self.assertEqual(err, "")
            data = state.load(batch)
            for rnd in data["members"]["app"]["rounds"]:
                if rnd["n"] == 1:
                    del rnd["steps"]["implement"]
            state.save(batch, data)
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "write the report there first, or run pl implement", err,
            )

    def test_bl160_t6_killed_job_counts_as_failed(self):
        with temp_dir(prefix="pl-test-bl160-t6-") as tmp:
            root, batch, wt = _failed(tmp)
            data = state.load(batch)
            state.set_step(
                data, "app", 1, "implement",
                outcome="RUNNING", job="j-1", detail="working",
            )
            state.save(batch, data)
            _write_report(wt, "done\n")
            _write_ok(wt, "x = 2\n")
            died = types.SimpleNamespace(
                name="DIED", detail="killed", rc=None,
            )
            with mock.patch.object(
                implement.jobs, "state", return_value=died,
            ):
                code, _, _ = _run_cli(
                    ["implement", batch, "--root", root, "--accept"]
                )
            self.assertEqual(code, 0)
            self.assertTrue(
                _step(batch, "app", 1, "implement")["detail"].startswith(
                    "accepted after FAILED: "
                    "job j-1 died before it finished"
                )
            )
            data = state.load(batch)
            state.set_step(
                data, "app", 1, "implement",
                outcome="RUNNING", job="j-1", detail="working",
            )
            state.save(batch, data)
            running = types.SimpleNamespace(
                name="RUNNING", detail="", rc=None,
            )
            with mock.patch.object(
                implement.jobs, "state", return_value=running,
            ):
                code, _, err = _run_cli(
                    ["implement", batch, "--root", root, "--accept"]
                )
            self.assertEqual(code, 2)
            self.assertIn("still RUNNING (job j-1)", err)

    def test_bl160_t7_remote_round_skips_compile_check(self):
        with temp_dir(prefix="pl-test-bl160-t7-") as tmp:
            root, batch, wt = _failed(tmp)
            data = state.load(batch)
            for rnd in data["members"]["app"]["rounds"]:
                if rnd["n"] == 1:
                    rnd["host"] = "box"
            state.save(batch, data)
            host = object()

            def fake_git_out(workdir, git_host, *args):
                if args[0] == "diff":
                    return "1\t0\tok.py\n"
                return ""

            with mock.patch.object(
                implement, "_round_host", return_value=(host, 0),
            ) as round_host, mock.patch.object(
                implement, "_report_text", return_value="done\n",
            ), mock.patch.object(
                implement, "_git_out", side_effect=fake_git_out,
            ), mock.patch.object(
                implement, "_compile_problems",
                side_effect=AssertionError,
            ):
                code, _, _ = _run_cli(
                    ["implement", batch, "--root", root, "--accept"]
                )
            self.assertEqual(code, 0)
            self.assertEqual(
                _step(batch, "app", 1, "implement")["outcome"],
                "DONE",
            )
            round_host.assert_called_once_with(root, "app", 1, "box")

    def test_bl160_t8_role_run_names_accept(self):
        with temp_dir(prefix="pl-test-bl160-t8-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)

            def fn(*args, **kwargs):
                _write_report(wt, "done\n")
                return DIED_RES

            with mock.patch.object(
                implement.fallback, "run_role", side_effect=fn
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 1)
            self.assertIn(
                "if the work is complete, keep it with: pl implement %s "
                "--member app --round 1 --accept" % batch,
                out,
            )

    def test_bl160_t9_refusal_names_accept(self):
        text = rounds.implement_refusal(
            {"implement": {"outcome": "FAILED"}}, 1, "app",
        )
        self.assertIn("run pl implement again to retry it", text)
        self.assertIn(
            "or pl implement --accept to keep work you have checked",
            text,
        )


if __name__ == "__main__":
    unittest.main()
