"""BL-181a: `pl job stop` ends every process; `pl waitfor --file --nonempty` (BL-181)."""

import io
import os
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from packleader import cli, jobs, waitfor
from tests.support import temp_dir


TICKER = """import signal
import sys
import time

if len(sys.argv) > 1 and sys.argv[1] == "deaf":
    try:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    except (OSError, ValueError, RuntimeError, AttributeError):
        pass
with open("ticks.txt", "a", encoding="utf-8", newline="\\n") as handle:
    for _ in range(400):
        handle.write("x")
        handle.flush()
        time.sleep(0.1)
"""

BETWEEN = """import subprocess
import sys

args = [sys.executable, "ticker.py"] + sys.argv[1:]
subprocess.Popen(args)
"""

MAIN = """import subprocess
import sys
import time

subprocess.run([sys.executable, "between.py"] + sys.argv[1:], check=False)
time.sleep(40)
"""

OUTER = """import os
import sys
import time

from packleader import jobs

inner = jobs.start(".", [sys.executable, "-c", "import time; time.sleep(40)"], tag="inner")
with open("inner.tmp", "w", encoding="utf-8", newline="\\n") as handle:
    handle.write(inner + "\\n")
os.replace("inner.tmp", "inner.txt")
time.sleep(40)
"""


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _wait_for(path, timeout=20.0, interval=0.1):
    deadline = time.monotonic() + timeout
    while True:
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read()
        except OSError:
            pass
        if time.monotonic() >= deadline:
            raise AssertionError("timed out waiting for %s" % path)
        time.sleep(interval)


def _wait_size(path, minimum, timeout=20.0, interval=0.1):
    deadline = time.monotonic() + timeout
    while True:
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        if size > minimum:
            return size
        if time.monotonic() >= deadline:
            raise AssertionError("timed out waiting for size of %s" % path)
        time.sleep(interval)


class StopEndsAllTest(unittest.TestCase):
    def _assert_stops(self, tmp, script, args=()):
        _write(os.path.join(tmp, "ticker.py"), TICKER)
        _write(os.path.join(tmp, "between.py"), BETWEEN)
        _write(os.path.join(tmp, "main.py"), MAIN)
        job_id = jobs.start(tmp, [sys.executable, script] + list(args), cwd=tmp, tag="job")
        try:
            _wait_size(os.path.join(tmp, "ticks.txt"), 2)
            self.assertTrue(jobs.stop(tmp, job_id))
            time.sleep(0.5)
            size = os.path.getsize(os.path.join(tmp, "ticks.txt"))
            time.sleep(1.0)
            self.assertEqual(os.path.getsize(os.path.join(tmp, "ticks.txt")), size)
        finally:
            try:
                jobs.stop(tmp, job_id)
            except Exception:
                pass
            try:
                jobs.kill_leftovers(tmp, job_id)
            except Exception:
                pass

    def test_t1_process_whose_parent_has_ended(self):
        with temp_dir(prefix="pl-test-bl181a-t1-") as tmp:
            self._assert_stops(tmp, "main.py")

    def test_t2_job_started_inside_goes_on(self):
        with temp_dir(prefix="pl-test-bl181a-t2-") as tmp:
            _write(os.path.join(tmp, "outer.py"), OUTER)
            root = str(Path(__file__).resolve().parent.parent)
            outer = jobs.start(tmp, [sys.executable, "outer.py"], cwd=tmp, tag="outer",
                               env={"PYTHONPATH": root})
            inner = None
            try:
                text = _wait_for(os.path.join(tmp, "inner.txt"))
                inner = text.strip()
                self.assertTrue(jobs.stop(tmp, outer))
                self.assertNotEqual(jobs.state(tmp, outer).name, "RUNNING")
                time.sleep(0.5)
                self.assertEqual(jobs.state(tmp, inner).name, "RUNNING")
                self.assertTrue(jobs.stop(tmp, inner))
            finally:
                try:
                    jobs.stop(tmp, outer)
                except Exception:
                    pass
                if inner is not None:
                    try:
                        jobs.stop(tmp, inner)
                    except Exception:
                        pass

    @unittest.skipIf(os.name == "nt", "POSIX only")
    def test_t3_process_that_ignores_sigterm(self):
        with temp_dir(prefix="pl-test-bl181a-t3-") as tmp:
            self._assert_stops(tmp, "ticker.py", ("deaf",))


class NonemptyTest(unittest.TestCase):
    def test_t4_waits_until_the_file_holds_something(self):
        with temp_dir(prefix="pl-test-bl181a-t4-") as tmp:
            path = os.path.join(tmp, "late.txt")
            calls = []

            def fake_sleep(s):
                if len(calls) == 0:
                    open(path, "w", encoding="utf-8", newline="\n").close()
                elif len(calls) == 1:
                    _write(path, "hello\n")
                calls.append(s)

            lines = []
            errs = []
            code = waitfor.run(path=path, sleep=fake_sleep, poll_s=0.01,
                               out=lines.append, err=errs.append, nonempty=True)
            self.assertEqual(code, 0)
            self.assertEqual(lines, ["FILE %s has content" % path])
            self.assertEqual(errs, [])

    def test_t5_empty_file_at_the_start_gets_note(self):
        with temp_dir(prefix="pl-test-bl181a-t5-") as tmp:
            path = os.path.join(tmp, "note.txt")
            calls = []

            def fake_sleep(s):
                if len(calls) == 0:
                    open(path, "w", encoding="utf-8", newline="\n").close()
                calls.append(s)

            lines = []
            errs = []
            code = waitfor.run(path=path, sleep=fake_sleep, poll_s=0.01,
                               out=lines.append, err=errs.append)
            self.assertEqual(code, 0)
            self.assertEqual(lines, ["FILE %s appeared" % path])
            self.assertEqual(errs, [])

            lines2 = []
            errs2 = []

            def boom(s):
                raise AssertionError("sleep should not be called")

            code = waitfor.run(path=path, sleep=boom, out=lines2.append, err=errs2.append)
            self.assertEqual(code, 0)
            self.assertEqual(lines2, ["FILE %s appeared" % path])
            self.assertEqual(len(errs2), 1)
            self.assertIn("was already there and is empty; add --nonempty", errs2[0])

            lines3 = []
            errs3 = []
            code = waitfor.run(path=tmp, sleep=boom, out=lines3.append, err=errs3.append)
            self.assertEqual(code, 0)
            self.assertEqual(lines3, ["FILE %s appeared" % tmp])
            self.assertEqual(errs3, [])

    def test_t6_command_line(self):
        with temp_dir(prefix="pl-test-bl181a-t6-") as tmp:
            path = os.path.join(tmp, "full.txt")
            _write(path, "data\n")
            captured = io.StringIO()
            with redirect_stdout(captured):
                code = cli.main(["waitfor", "--file", path, "--nonempty"])
            self.assertEqual(code, 0)
            self.assertIn("FILE %s has content" % path, captured.getvalue().strip().splitlines())
            captured_err = io.StringIO()
            with redirect_stderr(captured_err):
                code = cli.main(["waitfor", "--pid", "1", "--nonempty"])
            self.assertEqual(code, 2)
            self.assertIn("--nonempty goes with --file", captured_err.getvalue())


if __name__ == "__main__":
    unittest.main()
