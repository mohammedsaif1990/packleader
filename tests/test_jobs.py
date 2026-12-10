"""Jobs: start/state/stop (B2 item A1, tests T1-T3)."""

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import _jobrun, jobs
from tests.support import temp_dir


def _wait_state(root, job_id, names, timeout=20.0):
    deadline = time.time() + timeout
    current = None
    while True:
        current = jobs.state(root, job_id)
        if current.name in names:
            return current
        if time.time() >= deadline:
            raise AssertionError(
                "timed out waiting for %s, last=%r" % (names, current)
            )
        time.sleep(0.1)


def _write_json(root, job_id, started=None, argv=None):
    jobs_dir = Path(root) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "argv": argv if argv is not None else [sys.executable, "-c", "pass"],
        "cwd": None,
        "started": time.time() if started is None else started,
    }
    (jobs_dir / (job_id + ".json")).write_text(
        json.dumps(payload), encoding="utf-8"
    )
    return jobs_dir


class StartStateTest(unittest.TestCase):
    def test_b2_t1_start_reaches_done(self):
        with temp_dir(prefix="pl-test-jobs-t1-") as tmp:
            job_id = jobs.start(
                tmp, [sys.executable, "-c", "print('hi')"], tag="t1ok"
            )
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            out = (Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")).read_bytes()
            self.assertIn(b"hi", out)

            job3 = jobs.start(
                tmp, [sys.executable, "-c", "import sys; sys.exit(3)"],
                tag="t1rc3",
            )
            current = _wait_state(tmp, job3, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 3)

            job_bad = jobs.start(tmp, ["pl-no-such-cmd-xyz"], tag="t1bad")
            current = _wait_state(tmp, job_bad, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 127)
            out = (
                Path(tmp) / ".packleader" / "jobs" / (job_bad + ".out")
            ).read_bytes()
            self.assertIn(b"cannot run:", out)

            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(tmp, [sys.executable, "-c", "pass"], tag="a b")
            self.assertIn("bad tag", str(raised.exception))

            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(tmp, [], tag="t1empty")
            self.assertIn("empty command", str(raised.exception))

            first = jobs.start(
                tmp, [sys.executable, "-c", "pass"], tag="sametag"
            )
            second = jobs.start(
                tmp, [sys.executable, "-c", "pass"], tag="sametag"
            )
            self.assertNotEqual(first, second)
            self.assertEqual(
                _wait_state(tmp, first, ("DONE", "DIED")).name, "DONE"
            )
            self.assertEqual(
                _wait_state(tmp, second, ("DONE", "DIED")).name, "DONE"
            )


class StopStateTest(unittest.TestCase):
    def test_b2_t2_stop_and_handmade_states(self):
        with temp_dir(prefix="pl-test-jobs-t2-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import time; time.sleep(60)"],
                tag="t2sleep",
            )
            current = _wait_state(tmp, job_id, ("RUNNING",))
            self.assertEqual(current.name, "RUNNING")
            self.assertTrue(jobs.stop(tmp, job_id))
            current = _wait_state(tmp, job_id, ("DIED",))
            self.assertEqual(current.name, "DIED")
            self.assertFalse(jobs.stop(tmp, job_id))

        with temp_dir(prefix="pl-test-jobs-t2m-") as tmp:
            _write_json(tmp, "j-manual-now", started=time.time())
            current = jobs.state(tmp, "j-manual-now")
            self.assertEqual(current.name, "RUNNING")
            self.assertIsNone(current.rc)
            self.assertEqual(current.detail, "starting")

            _write_json(tmp, "j-manual-old", started=time.time() - 60.0)
            current = jobs.state(tmp, "j-manual-old")
            self.assertEqual(current.name, "DIED")
            self.assertEqual(current.detail, "never started")

            proc = subprocess.Popen([sys.executable, "-c", "pass"])
            proc.wait()
            jobs_dir = _write_json(tmp, "j-manual-pid")
            (jobs_dir / "j-manual-pid.pid").write_text(
                "%d\n" % proc.pid, encoding="utf-8"
            )
            current = jobs.state(tmp, "j-manual-pid")
            self.assertEqual(current.name, "DIED")
            self.assertEqual(current.detail, "no process")

            jobs_dir = _write_json(tmp, "j-manual-rc")
            (jobs_dir / "j-manual-rc.done").write_text("done\n", encoding="utf-8")
            (jobs_dir / "j-manual-rc.rc").write_text("x\n", encoding="utf-8")
            current = jobs.state(tmp, "j-manual-rc")
            self.assertEqual(current.name, "DIED")
            self.assertEqual(current.detail, "bad rc file")

            with self.assertRaises(jobs.JobError) as raised:
                jobs.state(tmp, "j-nope")
            self.assertIn("unknown job", str(raised.exception))


class GraceAndDetachTest(unittest.TestCase):
    def test_b2_t3_no_out_and_breakaway_retry(self):
        with temp_dir(prefix="pl-test-jobs-t3-") as tmp:
            real_popen = jobs.subprocess.Popen

            def _never_out(cmd, **kwargs):
                return real_popen(
                    [sys.executable, "-c", "pass"], **kwargs
                )

            with mock.patch.object(
                jobs.subprocess, "Popen", side_effect=_never_out
            ):
                with self.assertRaises(jobs.JobError) as raised:
                    jobs.start(
                        tmp,
                        [sys.executable, "-c", "print('hi')"],
                        tag="t3noout",
                        grace_s=0.5,
                    )
            self.assertIn("job did not start", str(raised.exception))

    @unittest.skipUnless(os.name == "nt", "Windows detach flags")
    def test_b2_t3_windows_breakaway_retry(self):
        with temp_dir(prefix="pl-test-jobs-t3w-") as tmp:
            real_popen = jobs.subprocess.Popen
            seen = []
            calls = {"n": 0}

            def _flaky(cmd, **kwargs):
                calls["n"] += 1
                seen.append(dict(kwargs))
                if calls["n"] == 1:
                    raise OSError("breakaway denied")
                return real_popen(cmd, **kwargs)

            with mock.patch.object(jobs.subprocess, "Popen", side_effect=_flaky):
                job_id = jobs.start(
                    tmp,
                    [sys.executable, "-c", "print('hi')"],
                    tag="t3win",
                )
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            self.assertGreaterEqual(len(seen), 2)
            flags = seen[1].get("creationflags", 0)
            self.assertEqual(flags & 0x01000000, 0)


class B2T10CwdArgvTest(unittest.TestCase):
    def test_b2_t10_cwd_resolved_and_argv(self):
        with temp_dir(prefix="pl-test-b2t10-") as tmp:
            root_resolved = str(Path(tmp).resolve())
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import os; print(os.getcwd())"],
                tag="b2t10a",
            )
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            out = (Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")).read_text(
                encoding="utf-8", errors="replace"
            ).strip()
            self.assertEqual(out, root_resolved)

            (Path(tmp) / "sub").mkdir(parents=True, exist_ok=True)
            sub_resolved = str((Path(tmp).resolve() / "sub").resolve())
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import os; print(os.getcwd())"],
                cwd="sub",
                tag="b2t10b",
            )
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            out = (Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")).read_text(
                encoding="utf-8", errors="replace"
            ).strip()
            self.assertEqual(out, sub_resolved)

            if os.name == "nt":
                script = Path(tmp) / "run.cmd"
                script.write_text("echo ran\r\n", encoding="utf-8")
                argv = ["./run.cmd"]
            else:
                script = Path(tmp) / "run.sh"
                script.write_text("#!/bin/sh\necho ran\n", encoding="utf-8")
                os.chmod(str(script), 0o755)
                argv = ["./run.sh"]
            job_id = jobs.start(tmp, argv, tag="b2t10c")
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)
            out = (Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")).read_bytes()
            self.assertIn(b"ran", out)


class B2T11IdStopRecheckTest(unittest.TestCase):
    def test_b2_t11_id_race_stop_proof_recheck(self):
        with temp_dir(prefix="pl-test-b2t11-") as tmp:
            with mock.patch.object(jobs, "_new_id", return_value="jb2t11fixed"):
                first = jobs.start(
                    tmp, [sys.executable, "-c", "pass"], tag="b2t11"
                )
                second = jobs.start(
                    tmp, [sys.executable, "-c", "pass"], tag="b2t11"
                )
            self.assertEqual(first, "jb2t11fixed")
            self.assertEqual(second, "jb2t11fixed-2")
            self.assertNotEqual(first, second)
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            self.assertTrue((jobs_dir / (first + ".json")).exists())
            self.assertTrue((jobs_dir / (second + ".json")).exists())
            _wait_state(tmp, first, ("DONE", "DIED"))
            _wait_state(tmp, second, ("DONE", "DIED"))

        with temp_dir(prefix="pl-test-b2t11stop-") as tmp:
            _write_json(tmp, "j-hand", started=time.time())
            (Path(tmp) / ".packleader" / "jobs" / "j-hand.pid").write_text(
                "999999\n", encoding="utf-8"
            )
            real_now = time.monotonic()
            clock = {"t": real_now}

            def _mono():
                clock["t"] += 1.0
                return clock["t"]

            patches = [
                mock.patch.object(jobs, "pid_alive", return_value=True),
                mock.patch.object(jobs.time, "sleep", return_value=None),
                mock.patch.object(jobs.time, "monotonic", side_effect=_mono),
            ]
            if os.name == "nt":
                patches.append(
                    mock.patch.object(
                        jobs.subprocess, "run",
                        return_value=mock.MagicMock(),
                    )
                )
            else:
                patches.append(
                    mock.patch.object(jobs.os, "killpg", return_value=None)
                )
                patches.append(
                    mock.patch.object(
                        jobs.os, "waitpid", return_value=(0, 0)
                    )
                )
            for patcher in patches:
                patcher.start()
            try:
                with self.assertRaises(jobs.JobError) as raised:
                    jobs.stop(tmp, "j-hand")
            finally:
                for patcher in reversed(patches):
                    patcher.stop()
            self.assertIn("could not stop", str(raised.exception))

        with temp_dir(prefix="pl-test-b2t11real-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import time; time.sleep(60)"],
                tag="b2t11sleep",
            )
            current = _wait_state(tmp, job_id, ("RUNNING",))
            self.assertEqual(current.name, "RUNNING")
            self.assertTrue(jobs.stop(tmp, job_id))

        with temp_dir(prefix="pl-test-b2t11re-") as tmp:
            jobs_dir = _write_json(tmp, "j-re", started=time.time())
            (jobs_dir / "j-re.pid").write_text("12345\n", encoding="utf-8")

            def _fake(pid):
                (jobs_dir / "j-re.rc").write_text("0\n", encoding="utf-8")
                (jobs_dir / "j-re.done").write_text("done\n", encoding="utf-8")
                return False

            with mock.patch.object(jobs, "pid_alive", side_effect=_fake):
                current = jobs.state(tmp, "j-re")
            self.assertEqual(current.name, "DONE")
            self.assertEqual(current.rc, 0)


class B3aEnvTest(unittest.TestCase):
    def test_b3a_t7_env_overlay(self):
        with temp_dir(prefix="pl-test-jobs-t7-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import os; print(os.environ['PL_T7'])"],
                env={"PL_T7": "seen"},
            )
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            out = (
                Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")
            ).read_text(encoding="utf-8", errors="replace")
            self.assertIn("seen", out)
            raw = (
                Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
            ).read_text(encoding="utf-8")
            data = json.loads(raw)
            self.assertNotIn("env", data)
            self.assertNotIn(
                "seen",
                [
                    str(v)
                    for k, v in data.items()
                    if k != "cwd" and not isinstance(v, list)
                ],
            )

    @unittest.skipUnless(os.name == "nt", "Windows env key casing")
    def test_b3a_t7_env_windows_path_key(self):
        with temp_dir(prefix="pl-test-jobs-t7w-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import os; print(os.environ['PATH'])"],
                env={"Path": tmp},
            )
            current = _wait_state(tmp, job_id, ("DONE", "DIED"))
            self.assertEqual(current.name, "DONE")
            out = (
                Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")
            ).read_text(encoding="utf-8", errors="replace").strip()
            self.assertEqual(out, tmp)


class Bl20JobsTest(unittest.TestCase):
    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t1_start_time(self):
        t = jobs.process_start_time(os.getpid())
        self.assertIsInstance(t, float)
        self.assertGreaterEqual(t, 0)
        self.assertLessEqual(
            abs(jobs.process_start_time(os.getpid()) - t), 0.01
        )
        self.assertIsNone(jobs.process_start_time(0x7FFFFFF0))

    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t2_state_and_stop_refuse_reused_pid(self):
        with temp_dir(prefix="pl-test-bl20-t2-") as tmp:
            t = jobs.process_start_time(os.getpid())
            jobs_dir = _write_json(tmp, "j1")
            (jobs_dir / "j1.pid").write_text(
                "%d\n%r\n" % (os.getpid(), t - 1000.0),
                encoding="utf-8",
            )
            current = jobs.state(tmp, "j1")
            self.assertEqual(current.name, "DIED")
            self.assertEqual(current.detail, "pid reused")
            self.assertFalse(jobs.stop(tmp, "j1"))
            self.assertTrue(jobs.pid_alive(os.getpid()))

    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t3_runner_writes_own_pid(self):
        with temp_dir(prefix="pl-test-bl20-t3-") as tmp:
            pid_path = Path(tmp) / ".packleader" / "jobs" / "j3.pid"
            jobs_dir = _write_json(
                tmp,
                "j3",
                argv=[
                    sys.executable,
                    "-c",
                    "import os, sys; sys.exit(0 if os.path.exists(sys.argv[1]) else 3)",
                    str(pid_path),
                ],
            )
            self.assertFalse((jobs_dir / "j3.pid").exists())
            self.assertEqual(_jobrun.main([str(jobs_dir), "j3"]), 0)
            self.assertEqual(
                (jobs_dir / "j3.rc").read_text(encoding="utf-8").strip(),
                "0",
            )
            first = (
                (jobs_dir / "j3.pid")
                .read_text(encoding="utf-8")
                .splitlines()[0]
                .strip()
            )
            self.assertEqual(first, str(os.getpid()))

    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t4_real_job_records_ctime(self):
        with temp_dir(prefix="pl-test-bl20-t4-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import time; time.sleep(30)"],
            )
            try:
                current = _wait_state(tmp, job_id, ("RUNNING",))
                self.assertEqual(current.name, "RUNNING")
                jobs_dir = Path(tmp) / ".packleader" / "jobs"
                lines = (
                    (jobs_dir / (job_id + ".pid"))
                    .read_text(encoding="utf-8")
                    .splitlines()
                )
                self.assertGreaterEqual(len(lines), 2)
                pid = int(lines[0].strip())
                ctime = float(lines[1].strip())
                self.assertTrue(jobs.pid_matches(pid, ctime))
                self.assertTrue(jobs.stop(tmp, job_id))
                self.assertNotEqual(
                    jobs.state(tmp, job_id).name, "RUNNING"
                )
            finally:
                try:
                    jobs.stop(tmp, job_id)
                except Exception:
                    pass

    def test_bl20_t5_old_pid_file_guard(self):
        with temp_dir(prefix="pl-test-bl20-t5-") as tmp:
            jobs_dir = _write_json(tmp, "j5")
            (jobs_dir / "j5.pid").write_text(
                "%d\n" % os.getpid(), encoding="utf-8"
            )
            current = jobs.state(tmp, "j5")
            self.assertEqual(current.name, "RUNNING")

    @unittest.skipUnless(
        jobs.process_start_time(os.getpid()) is not None,
        "no creation time",
    )
    def test_bl20_t9_stop_rechecks_identity(self):
        with temp_dir(prefix="pl-test-bl20-t9-") as tmp:
            t = jobs.process_start_time(os.getpid())
            jobs_dir = _write_json(tmp, "j9")
            (jobs_dir / "j9.pid").write_text(
                "%d\n%r\n" % (os.getpid(), t - 1000.0),
                encoding="utf-8",
            )
            with mock.patch.object(
                jobs,
                "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                with mock.patch.object(
                    jobs.subprocess, "run"
                ) as mock_run:
                    with mock.patch.object(
                        jobs.os, "killpg", create=True
                    ) as mock_killpg:
                        self.assertFalse(jobs.stop(tmp, "j9"))
                        mock_killpg.assert_not_called()
                    mock_run.assert_not_called()


class Bl22bStartTest(unittest.TestCase):
    def test_bl22b_t7_cleanup_failure_surfaces(self):
        with temp_dir(prefix="pl-test-bl22b-t7-") as tmp:
            with mock.patch.object(
                jobs, "stop",
                side_effect=jobs.JobError("pid 1 still running"),
            ):
                with mock.patch.object(
                    jobs.subprocess, "Popen",
                    return_value=mock.MagicMock(pid=os.getpid()),
                ):
                    with self.assertRaises(jobs.JobError) as raised:
                        jobs.start(
                            tmp,
                            [sys.executable, "-c", "pass"],
                            grace_s=0.0,
                        )
            text = str(raised.exception)
            self.assertIn("cleanup stop failed", text)
            self.assertIn("pid 1 still running", text)


class Bl22cStartTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows batch path")
    def test_bl22c_t4_batch_unsafe_refused(self):
        import glob
        with temp_dir(prefix="pl-test-bl22c-t4-") as tmp:
            sub = Path(tmp) / "sub"
            sub.mkdir(parents=True, exist_ok=True)
            (sub / "a&b.cmd").write_text(
                "@echo hi\r\n", encoding="utf-8"
            )
            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(tmp, ["sub/a&b.cmd"])
            self.assertIn(
                "unsupported character in batch path",
                str(raised.exception),
            )
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            self.assertEqual(
                glob.glob(str(jobs_dir / "*.json")), []
            )
            with self.assertRaises(jobs.JobError) as raised2:
                jobs.start(tmp, ["sub/a&b.BAT"])
            self.assertIn(
                "unsupported character in batch path",
                str(raised2.exception),
            )
            self.assertEqual(
                glob.glob(str(jobs_dir / "*.json")), []
            )

    @unittest.skipUnless(os.name == "nt", "Windows batch path")
    def test_bl22c_t5_plain_batch_allowed(self):
        with temp_dir(prefix="pl-test-bl22c-t5-") as tmp:
            sub = Path(tmp) / "sub"
            sub.mkdir(parents=True, exist_ok=True)
            (sub / "ok.cmd").write_text(
                "@echo ok\r\n", encoding="utf-8"
            )
            job_id = jobs.start(tmp, ["sub/ok.cmd"])
            try:
                self.assertIsInstance(job_id, str)
                jobs_dir = Path(tmp) / ".packleader" / "jobs"
                self.assertTrue(
                    (jobs_dir / (job_id + ".json")).exists()
                )
            finally:
                try:
                    jobs.stop(tmp, job_id)
                except jobs.JobError:
                    pass

    @unittest.skipUnless(os.name == "nt", "Windows batch path")
    def test_bl22c_t8_path_resolved_batch_refused(self):
        import glob
        with temp_dir(prefix="pl-test-bl22c-t8-") as tmp:
            bindir = Path(tmp) / "p%x"
            bindir.mkdir(parents=True, exist_ok=True)
            (bindir / "tool.cmd").write_text(
                "@echo ok\r\n", encoding="utf-8"
            )
            with self.assertRaises(jobs.JobError) as raised:
                jobs.start(tmp, ["tool"], env={"PATH": str(bindir)})
            self.assertIn(
                "unsupported character in batch path",
                str(raised.exception),
            )
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            self.assertEqual(
                glob.glob(str(jobs_dir / "*.json")), []
            )


if __name__ == "__main__":
    unittest.main()
