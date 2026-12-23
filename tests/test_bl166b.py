"""BL-166 part B: a silent host ends the wait as LOST; the next round takes up gates."""

import json
import os
import time
import unittest
from unittest import mock

from packleader import gate
from packleader import jobs
from packleader.jobs import Event, JobError, JobState
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_remote_gate import _add_round, _new_batch, _write_pack
from tests.test_round_cmd import _gates_config
from tests.test_verify import _git, _open_round, _run
from tests.test_watch_host import _mk_host_job


GATES_EXTRA = '[members.app.gates]\nbuild = "make {branch}"\ntest = "make test"'
HOST_WT = "/srv/app-wt/fix1"


def _write_job(root, job_id, argv, cwd, host=None):
    jobs_dir = os.path.join(str(root), ".packleader", "jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    payload = {
        "argv": list(argv),
        "cwd": cwd,
        "started": time.time(),
    }
    if host is not None:
        payload["host"] = host
    with open(
        os.path.join(jobs_dir, job_id + ".json"), "w",
        encoding="utf-8", newline="\n",
    ) as handle:
        json.dump(payload, handle)


def _fake_starter(tags, counter):
    def _fake_start(root, argv, cwd=None, tag="job", **kwargs):
        counter["n"] += 1
        job_id = "j%d-%s" % (counter["n"], tag)
        _write_job(
            root, job_id, list(argv),
            None if cwd is None else str(cwd),
            host=kwargs.get("host"),
        )
        tags.append(tag)
        return job_id
    return _fake_start


def _host_round(tmp):
    root = os.path.join(str(tmp), "root")
    os.makedirs(root, exist_ok=True)
    _write_pack(root, member_extra=GATES_EXTRA)
    batch = _new_batch(root)
    n = _add_round(
        batch, host="box", worktree=HOST_WT, branch="b", base_sha="h",
    )
    _write_job(root, "j-b", ["sh", "-c", "make b"], HOST_WT, host="box")
    _write_job(root, "j-t", ["sh", "-c", "make test"], HOST_WT, host="box")
    data = state.load(batch)
    state.set_step(
        data, "app", n, "gates",
        jobs={"build": "j-b", "test": "j-t"},
        trees={"build": "t1", "test": "t1"},
    )
    state.save(batch, data)
    state.write_tracker(batch, data)
    return root, batch, n


class Bl166bT1WatchTest(unittest.TestCase):
    def test_t1_recovers_inside_window(self):
        with temp_dir(prefix="pl-test-bl166b-t1-") as tmp:
            job_id = _mk_host_job(tmp, out=b"")
            answers = (
                [JobError("ssh fakehost: x")] * 14
                + [JobState("RUNNING", None, "")]
                + [JobError("ssh fakehost: x")] * 14
                + [JobState("DONE", 0, "")]
            )
            now = [1000.0]

            def _clock():
                return now[0]

            def _sleep(s):
                now[0] += s

            with mock.patch(
                "packleader.remote_win.state", side_effect=answers
            ), mock.patch(
                "packleader.remote_win.fetch_out", return_value=None
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        silent_min=float("inf"),
                        sleep=_sleep, clock=_clock,
                    )
                )
            self.assertEqual([e.kind for e in events], ["DONE"])


class Bl166bT2WaitTest(unittest.TestCase):
    def test_t2_wait_lost_exit_6(self):
        with temp_dir(prefix="pl-test-bl166b-t2-") as tmp:
            job_id = "j-wait-1"
            _write_job(
                tmp, job_id, ["sh", "-c", "x"], HOST_WT,
                host="fakehost",
            )
            jobs_dir = os.path.join(str(tmp), ".packleader", "jobs")
            with open(
                os.path.join(jobs_dir, job_id + ".pid"), "w",
                encoding="utf-8", newline="\n",
            ) as handle:
                handle.write("123\n")
            with open(
                os.path.join(jobs_dir, job_id + ".out"), "w",
                encoding="utf-8", newline="\n",
            ) as handle:
                handle.write("old line\n")
            with mock.patch(
                "packleader.remote_win.state",
                side_effect=JobError("ssh fakehost: connect failed"),
            ), mock.patch.object(jobs, "HOST_LOST_S", 0):
                code, out, err = _run(
                    ["wait", job_id, "--root", str(tmp)]
                )
            self.assertEqual(code, 6)
            self.assertIn("host fakehost gave no answer", out)
            self.assertIn("ask again with: pl wait %s" % job_id, out)
            self.assertNotIn("old line", out)


class Bl166bT3TakeUpHostTest(unittest.TestCase):
    def _run_take_up(self, states, tree=("t1", "")):
        with temp_dir(prefix="pl-test-bl166b-t3-") as tmp:
            root, batch, n = _host_round(tmp)

            def _state(root0, job_id):
                value = states[job_id]
                if isinstance(value, Exception):
                    raise value
                return value

            with mock.patch(
                "packleader.jobs.state", side_effect=_state
            ), mock.patch(
                "packleader.remote_git.tree_or_error",
                return_value=tree,
            ) as tree_mock:
                try:
                    result = gate.take_up(
                        root, batch, ["build", "test"], "app", n
                    )
                except JobError as exc:
                    return ("error", str(exc), tree_mock.call_count)
                return ("ok", result, tree_mock.call_count)

    def test_t3_take_up_matrix(self):
        both = {
            "j-b": JobState("RUNNING", None, ""),
            "j-t": JobState("DONE", 0, ""),
        }
        kind, result, trees = self._run_take_up(both)
        self.assertEqual(
            (kind, result, trees),
            ("ok", {"build": "j-b", "test": "j-t"}, 1),
        )
        only_build = dict(
            both, **{"j-t": JobState("DONE", 1, "")}
        )
        kind, result, trees = self._run_take_up(only_build)
        self.assertEqual(
            (kind, result, trees), ("ok", {"build": "j-b"}, 1)
        )
        both_fail = {
            "j-b": JobState("DONE", 1, ""),
            "j-t": JobState("DONE", 1, ""),
        }
        kind, result, trees = self._run_take_up(both_fail)
        self.assertEqual((kind, result, trees), ("ok", {}, 0))
        kind, result, trees = self._run_take_up(both, tree=("t2", ""))
        self.assertEqual((kind, result, trees), ("ok", {}, 1))
        boom = dict(both, **{"j-b": JobError("connect failed")})
        kind, result, trees = self._run_take_up(boom)
        self.assertEqual(kind, "error")
        self.assertIn("connect failed", result)
        kind, result, trees = self._run_take_up(
            both, tree=(None, "no route")
        )
        self.assertEqual(kind, "error")
        self.assertIn("fix1: no route", result)

    def test_t3_changed_command_not_taken(self):
        with temp_dir(prefix="pl-test-bl166b-t3c-") as tmp:
            root, batch, n = _host_round(tmp)
            for argv in (
                ["sh", "-c", "make old"], ["bash", "-c", "make b"]
            ):
                _write_job(root, "j-b", argv, HOST_WT, host="box")
                with mock.patch(
                    "packleader.jobs.state",
                    return_value=JobState("DONE", 0, ""),
                ), mock.patch(
                    "packleader.remote_git.tree_or_error",
                    return_value=("t1", ""),
                ) as tree_mock:
                    result = gate.take_up(
                        root, batch, ["build", "test"], "app", n
                    )
                self.assertEqual(result, {"test": "j-t"})
                self.assertEqual(tree_mock.call_count, 1)


class Bl166bT4TakeUpLocalTest(unittest.TestCase):
    def test_t4_empty_trees_and_local(self):
        with temp_dir(prefix="pl-test-bl166b-t4-") as tmp:
            root, batch, n = _host_round(tmp)
            data = state.load(batch)
            state.set_step(
                data, "app", n, "gates",
                jobs={"build": "j-b", "test": "j-t"}, trees={},
            )
            state.save(batch, data)
            with mock.patch(
                "packleader.remote_git.tree_or_error",
                return_value=("t1", ""),
            ) as tree_mock:
                result = gate.take_up(
                    root, batch, ["build", "test"], "app", n
                )
            self.assertEqual(result, {})
            self.assertEqual(tree_mock.call_count, 0)
        with temp_dir(prefix="pl-test-bl166b-t4b-") as tmp:
            root = os.path.join(str(tmp), "root")
            os.makedirs(root, exist_ok=True)
            _write_pack(
                root, local_member=True,
                member_extra='[members.app.gates]\na = "echo hi"',
            )
            wt = os.path.join(str(tmp), "wt")
            os.makedirs(wt, exist_ok=True)
            batch = _new_batch(root)
            n = _add_round(batch, worktree=wt)
            root_abs = os.path.abspath(root)
            wt_abs = os.path.abspath(wt)
            argv = gate._local_argv(
                gate._base_argv(), "worktree", root_abs, wt_abs,
                "echo hi",
            )
            _write_job(root, "j-a", argv, root_abs)
            data = state.load(batch)
            state.set_step(
                data, "app", n, "gates",
                jobs={"a": "j-a"}, trees={"a": "t1"},
            )
            state.save(batch, data)
            with mock.patch(
                "packleader.jobs.state",
                return_value=JobState("DONE", 0, ""),
            ), mock.patch(
                "packleader.fingerprint.tree_fingerprint",
                return_value="t1",
            ):
                result = gate.take_up(root, batch, ["a"], "app", n)
            self.assertEqual(result, {"a": "j-a"})
            with mock.patch(
                "packleader.jobs.state",
                return_value=JobState("DONE", 0, ""),
            ), mock.patch(
                "packleader.fingerprint.tree_fingerprint",
                return_value=None,
            ):
                result = gate.take_up(root, batch, ["a"], "app", n)
            self.assertEqual(result, {})


LOST_LINE = (
    "LOST 12:00 host box gave no answer for 15 min: "
    "ssh box: connect failed; job j1-gate-a may still run "
    "there, ask again with: pl wait j1-gate-a"
)


class Bl166bT5RoundTakeUpTest(unittest.TestCase):
    def test_t5_lost_then_take_up(self):
        with temp_dir(prefix="pl-test-bl166b-t5-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            tags = []
            counter = {"n": 0}
            fake_start = _fake_starter(tags, counter)

            def _state(root, job_id):
                if job_id == "j1-gate-a":
                    return JobState("DONE", 1, "")
                return JobState("DONE", 0, "")

            args = [
                "round", ctx["batch"], "-m", "msg",
                "--root", ctx["root"],
            ]
            with mock.patch(
                "packleader.jobs.start", side_effect=fake_start
            ), mock.patch(
                "packleader.jobs.watch",
                return_value=iter([Event("LOST", LOST_LINE)]),
            ), mock.patch(
                "packleader.jobs.state", side_effect=_state
            ):
                code, out, err = _run(args)
            self.assertEqual(code, 2)
            self.assertIn("round: " + LOST_LINE, out)
            self.assertIn("run the same pl round again", out)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at gates (rc 2)"
            )
            self.assertEqual(tags, ["gate-a", "gate-b"])
            old_head = _git(
                ctx["repo"], "rev-parse", "HEAD"
            ).strip()
            with mock.patch(
                "packleader.jobs.start", side_effect=fake_start
            ), mock.patch(
                "packleader.jobs.watch", return_value=iter([]),
            ), mock.patch(
                "packleader.jobs.state", side_effect=_state
            ):
                code, out, err = _run(args)
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "round: gate b taken up from the last run, "
                "job j2-gate-b",
                out,
            )
            self.assertIn("round: gates ok (2 gates)", out)
            self.assertNotIn("gate a taken up", out)
            self.assertEqual(tags, ["gate-a", "gate-b", "gate-a"])
            new_head = _git(
                ctx["repo"], "rev-parse", "HEAD"
            ).strip()
            self.assertNotEqual(new_head, old_head)


class Bl166bT6RoundRetakeTest(unittest.TestCase):
    def test_t6_changed_tree_starts_all_again(self):
        with temp_dir(prefix="pl-test-bl166b-t6-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            tags = []
            counter = {"n": 0}
            fake_start = _fake_starter(tags, counter)
            args = [
                "round", ctx["batch"], "-m", "msg",
                "--root", ctx["root"],
            ]
            with mock.patch(
                "packleader.jobs.start", side_effect=fake_start
            ), mock.patch(
                "packleader.jobs.watch",
                return_value=iter([Event("LOST", LOST_LINE)]),
            ), mock.patch(
                "packleader.jobs.state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _run(args)
            self.assertEqual(code, 2)
            (ctx["repo"] / "a.py").write_text(
                "x = 3\n", encoding="utf-8", newline="\n"
            )
            with mock.patch(
                "packleader.jobs.start", side_effect=fake_start
            ), mock.patch(
                "packleader.jobs.watch", return_value=iter([]),
            ), mock.patch(
                "packleader.jobs.state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _run(args)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("taken up", out)
            self.assertEqual(len(tags), 4)


class Bl166bT7RoundHostLostTest(unittest.TestCase):
    def test_t7_lost_state_stops_round(self):
        with temp_dir(prefix="pl-test-bl166b-t7-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a",))
            tags = []
            counter = {"n": 0}
            with mock.patch(
                "packleader.jobs.start",
                side_effect=_fake_starter(tags, counter),
            ), mock.patch(
                "packleader.jobs.watch", return_value=iter([]),
            ), mock.patch(
                "packleader.jobs.state",
                side_effect=JobError("ssh box: connect failed"),
            ), mock.patch(
                "packleader.jobs.on_host", return_value=True,
            ):
                code, out, err = _run(
                    [
                        "round", ctx["batch"], "-m", "msg",
                        "--root", ctx["root"],
                    ]
                )
            self.assertEqual(code, 2)
            self.assertIn("ssh box: connect failed", out)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at gates (rc 2)"
            )


if __name__ == "__main__":
    unittest.main()
