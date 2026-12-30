"""One call per host for `pl job list` and `pl status` (BL-173, tests T1-T6)."""

import contextlib
import io
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, jobs
from packleader import remote_posix
from packleader import remote_win
from tests.support import temp_dir
from tests.test_remote_win import FAKE_HOST, _FakeCwd
from tests.test_status import _mk_done

DEAD_PID = 99999999


def _mk_host(tmp, job_id, pid, host="far", host_dir=None):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    payload = {"argv": ["x"], "cwd": None, "started": 0.0, "host": host}
    if host_dir is not None:
        payload["host_dir"] = host_dir
    with open(str(jobs_dir / (job_id + ".json")), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload))
    with open(str(jobs_dir / (job_id + ".pid")), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("%d\n" % pid)
    return jobs_dir


def _write_login_file(login, name, text, newline):
    with open(os.path.join(login, ".packleader", "jobs", name), "w", encoding="utf-8", newline=newline) as handle:
        handle.write(text)


def _run(*argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return (code, out.getvalue(), err.getvalue())


class HostStatesTest(unittest.TestCase):
    def test_bl173_t1_one_call_reads_every_job(self):
        runner = remote_win if os.name == "nt" else remote_posix
        with _FakeCwd(self) as login:
            jobs_dir = os.path.join(login, ".packleader", "jobs")
            os.makedirs(jobs_dir, exist_ok=True)
            _write_login_file(login, "j1-a.done", "done\n", "\n")
            _write_login_file(login, "j1-a.rc", "0\n", "\n")
            _write_login_file(login, "j2-b.done", "done\n", "\n")
            _write_login_file(login, "j3-c.done", "done\n", "\n")
            if os.name == "nt":
                _write_login_file(login, "j3-c.rc", "3\r\n", "")
            else:
                _write_login_file(login, "j3-c.rc", "3", "")
            pairs = [
                ("j1-a", DEAD_PID),
                ("j2-b", DEAD_PID),
                ("j5-e", DEAD_PID),
                ("j3-c", os.getpid()),
                ("j4-d", os.getpid()),
            ]
            orig = remote_win.subprocess.run
            with mock.patch.object(remote_win.subprocess, "run", side_effect=orig) as calls:
                found = runner.states(FAKE_HOST, pairs)
            self.assertEqual(found["j1-a"], jobs.JobState("DONE", 0, ""))
            self.assertEqual(found["j2-b"], jobs.JobState("DIED", None, "bad rc file"))
            self.assertEqual(found["j3-c"], jobs.JobState("DONE", 3, ""))
            self.assertEqual(found["j4-d"], jobs.JobState("DIED", None, "pid reused"))
            self.assertEqual(found["j5-e"], jobs.JobState("DIED", None, "no process"))
            self.assertEqual(calls.call_count, 1)

    def test_bl173_t2_cut_answer_is_refused(self):
        for text in ("", "LIVE 5\n", "LIVE 5\nEND\nextra\n"):
            with self.assertRaises(jobs.JobError) as ctx:
                remote_win.read_states("far", text, [("j1", 5)])
            self.assertEqual(str(ctx.exception), "ssh far: bad state reply")

    def test_bl173_t3_limit_ends_the_call_without_a_retry(self):
        with mock.patch.object(
            remote_win.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 2)
        ) as calls:
            with mock.patch.object(remote_win.time, "sleep") as slept:
                with self.assertRaises(jobs.JobError) as ctx:
                    remote_win.run_ps("far", "x", limit_s=2)
        self.assertEqual(str(ctx.exception), "ssh far: no answer in time")
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(calls.call_args[1].get("timeout"), 2)
        slept.assert_not_called()
        failed = subprocess.CompletedProcess(
            args=["ssh"],
            returncode=255,
            stdout="",
            stderr="ssh: connect to host far port 22: Connection refused\n",
        )
        with mock.patch.object(remote_win.subprocess, "run", return_value=failed) as calls2:
            with mock.patch.object(remote_win.time, "sleep") as slept2:
                with self.assertRaises(jobs.JobError) as ctx2:
                    remote_win.run_ps("far", "x", limit_s=2)
        self.assertIn("Connection refused", str(ctx2.exception))
        self.assertEqual(calls2.call_count, 1)
        self.assertEqual(calls2.call_args[1].get("timeout"), 2)
        slept2.assert_not_called()


class JobListHostsTest(unittest.TestCase):
    def test_bl173_t4_known_rows_first_then_one_call_per_host(self):
        with temp_dir(prefix="pl-test-bl173-t4-") as tmp:
            _mk_done(tmp, "j9-local", rc=0)
            _mk_host(tmp, "j1-far", 111, host="far")
            _mk_host(tmp, "j2-far", 222, host="far")
            _mk_host(tmp, "j3-far", 333, host="far")
            _mk_host(tmp, "j4-lost", 444, host="lost")
            calls = {}

            def _fake_states(alias, pairs, host_dir=None, limit_s=None):
                self.assertGreater(limit_s, 0)
                self.assertLessEqual(limit_s, jobs.HOST_ASK_S)
                calls.setdefault(alias, []).append(list(pairs))
                if alias == "lost":
                    raise jobs.JobError("ssh lost: no answer in time")
                return {
                    "j1-far": jobs.JobState("DONE", 0, ""),
                    "j2-far": jobs.JobState("RUNNING", None, ""),
                    "j3-far": jobs.JobState("DIED", None, "no process"),
                }

            with mock.patch.object(remote_win, "states", side_effect=_fake_states):
                code, out, err = _run("job", "list", "--root", tmp)
            self.assertEqual(code, 0)
            self.assertEqual(
                [line.split(" ")[0] for line in out.splitlines()],
                ["j9-local", "j1-far", "j2-far", "j3-far", "j4-lost"],
            )
            self.assertIn("j4-lost UNKNOWN", out)
            self.assertEqual(
                err,
                "packleader: host lost: state of 1 jobs unknown: ssh lost: no answer in time\n",
            )
            self.assertEqual(sorted(calls), ["far", "lost"])
            self.assertEqual(len(calls["far"]), 1)
            self.assertEqual(len(calls["lost"]), 1)
            self.assertEqual(sorted(job for job, _ in calls["far"][0]), ["j1-far", "j2-far", "j3-far"])
            self.assertEqual([job for job, _ in calls["lost"][0]], ["j4-lost"])
            calls.clear()
            with mock.patch.object(remote_win, "states", side_effect=_fake_states):
                code, out, err = _run("job", "list", "--root", tmp, "--running")
            self.assertEqual(code, 0)
            self.assertIn("j2-far", out)
            self.assertIn("j4-lost", out)
            self.assertNotIn("j1-far", out)
            self.assertNotIn("j3-far", out)
            self.assertNotIn("j9-local", out)
            self.assertEqual(sorted(job for job, _ in calls["far"][0]), ["j2-far", "j3-far"])
            self.assertIn(
                "packleader: host lost: state of 1 jobs unknown: ssh lost: no answer in time",
                err,
            )

    def test_bl173_t5_a_kept_end_needs_no_host(self):
        with temp_dir(prefix="pl-test-bl173-t5-") as tmp:
            _mk_host(tmp, "j1-far", 111, host="far")
            with mock.patch.object(
                remote_win, "state", return_value=jobs.JobState("DONE", 7, "")
            ) as asked:
                first = jobs.state(tmp, "j1-far")
                second = jobs.state(tmp, "j1-far")
            self.assertEqual(first, jobs.JobState("DONE", 7, ""))
            self.assertEqual(second, jobs.JobState("DONE", 7, ""))
            self.assertEqual(asked.call_count, 1)

            def _no_host(*args, **kwargs):
                raise AssertionError("host asked again")

            with mock.patch.object(remote_win, "states", side_effect=_no_host):
                code, out, err = _run("job", "list", "--root", tmp)
            self.assertEqual(code, 0)
            self.assertIn("j1-far DONE rc=7", out)
            self.assertEqual(err, "")

    def test_bl173_t6_second_folder_of_a_lost_host_is_not_asked(self):
        with temp_dir(prefix="pl-test-bl173-t6-") as tmp:
            _mk_host(tmp, "j1-far", 111, host="far", host_dir="C:/a/jobs")
            _mk_host(tmp, "j2-far", 222, host="far", host_dir="C:/b/jobs")

            def _fails(alias, pairs, host_dir=None, limit_s=None):
                raise jobs.JobError("ssh far: no answer in time")

            with mock.patch.object(remote_win, "states", side_effect=_fails) as asked:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(["status", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(asked.call_count, 1)
            self.assertEqual(out.getvalue().count("UNKNOWN"), 2)


if __name__ == "__main__":
    unittest.main()
