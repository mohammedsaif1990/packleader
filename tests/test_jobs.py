"""Jobs: start/state/stop (B2 item A1, tests T1-T3)."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs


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
        with tempfile.TemporaryDirectory(prefix="pl-test-jobs-t1-") as tmp:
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


class StopStateTest(unittest.TestCase):
    def test_b2_t2_stop_and_handmade_states(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-jobs-t2-") as tmp:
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

        with tempfile.TemporaryDirectory(prefix="pl-test-jobs-t2m-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="pl-test-jobs-t3-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="pl-test-jobs-t3w-") as tmp:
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


if __name__ == "__main__":
    unittest.main()
