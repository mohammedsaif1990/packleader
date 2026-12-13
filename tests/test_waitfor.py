"""BL-87a: `pl waitfor` blocks until a process exits or a file appears."""

import io
import os
import unittest
from contextlib import redirect_stderr

from packleader import cli, waitfor
from tests.support import temp_dir


class Bl87aWaitforTest(unittest.TestCase):
    def test_bl87a_t1_pid_gone_returns_at_once(self):
        def boom(s):
            raise AssertionError("sleep should not be called")
        lines = []
        code = waitfor.run(pid=4242, alive=lambda p: False, sleep=boom, out=lines.append)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["PID 4242 ended"])

    def test_bl87a_t2_pid_ends_after_two_polls_and_file_appears(self):
        states = [True, True, False]
        sleeps = []
        lines = []
        code = waitfor.run(
            pid=4242,
            alive=lambda p: states.pop(0),
            sleep=lambda s: sleeps.append(s),
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(lines, ["PID 4242 ended"])
        with temp_dir(prefix="pl-test-bl87a-t2-") as tmp:
            path = os.path.join(tmp, "done.txt")
            polls = []
            def _sleep(s):
                polls.append(s)
                if len(polls) == 1:
                    open(path, "w", encoding="utf-8", newline="\n").close()
            file_lines = []
            file_code = waitfor.run(path=path, sleep=_sleep, out=file_lines.append)
            self.assertEqual(file_code, 0)
            self.assertEqual(file_lines, ["FILE %s appeared" % path])

    def test_bl87a_t3_timeout_returns_3(self):
        ticks = [0, 30, 61]
        lines = []
        code = waitfor.run(
            pid=4242,
            alive=lambda p: True,
            sleep=lambda s: None,
            clock=lambda: ticks.pop(0),
            timeout_min=1,
            out=lines.append,
        )
        self.assertEqual(code, 3)
        self.assertTrue(lines[-1].startswith("TIMEOUT after 1 min waiting for PID 4242"))

    def test_bl87a_t4_needs_exactly_one_target(self):
        lines = []
        self.assertEqual(waitfor.run(out=lines.append), 2)
        self.assertEqual(lines, [])
        self.assertEqual(waitfor.run(pid=1, path="x", out=lines.append), 2)
        self.assertEqual(lines, [])

    def test_bl87a_t5_cli_rejects_bad_arguments_and_waits_for_file(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["waitfor"]), 2)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["waitfor", "--pid", "1", "--file", "x"]), 2)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["waitfor", "--pid", "1", "--poll", "0"]), 2)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["waitfor", "--pid", "1", "--timeout", "0"]), 2)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["waitfor", "--pid", "0"]), 2)
        with temp_dir(prefix="pl-test-bl87a-t5-") as tmp:
            path = os.path.join(tmp, "there.txt")
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("ready\n")
            self.assertEqual(cli.main(["waitfor", "--file", path]), 0)


if __name__ == "__main__":
    unittest.main()
