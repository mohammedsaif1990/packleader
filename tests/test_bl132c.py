"""BL-132c: `pl waitfor --pid` says when the process was already gone."""

import io
import os
import unittest
from contextlib import redirect_stderr

from packleader import waitfor
from tests.support import temp_dir


class GonePidNoteTest(unittest.TestCase):
    def test_bl132c_t1_gone_pid_writes_note_to_err(self):
        def boom(s):
            raise AssertionError("sleep should not be called")
        lines = []
        errs = []
        code = waitfor.run(pid=4242, alive=lambda p: False, sleep=boom, out=lines.append, err=errs.append)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["PID 4242 ended"])
        self.assertEqual(len(errs), 1)
        self.assertIn("PID 4242 was not running when the wait started", errs[0])
        self.assertIn("wait on the job's own PID or on a file the job writes", errs[0])

    def test_bl132c_t2_pid_ending_later_writes_no_note(self):
        states = [True, True, False]
        lines = []
        errs = []
        code = waitfor.run(
            pid=7,
            alive=lambda p: states.pop(0),
            sleep=lambda s: None,
            out=lines.append,
            err=errs.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["PID 7 ended"])
        self.assertEqual(errs, [])

    def test_bl132c_t3_file_path_writes_no_note(self):
        with temp_dir(prefix="pl-test-bl132c-") as tmp:
            path = os.path.join(tmp, "done.txt")
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("done\n")
            lines = []
            errs = []
            code = waitfor.run(path=path, out=lines.append, err=errs.append)
            self.assertEqual(code, 0)
            self.assertEqual(errs, [])

    def test_bl132c_t4_default_err_writes_note_to_stderr(self):
        lines = []
        captured = io.StringIO()
        with redirect_stderr(captured):
            code = waitfor.run(pid=4242, alive=lambda p: False, out=lines.append)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["PID 4242 ended"])
        self.assertIn("PID 4242 was not running when the wait started", captured.getvalue())


if __name__ == "__main__":
    unittest.main()
