"""BL-45: `pl wait` takes several job ids."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

from packleader import cli, jobs
from tests.support import temp_dir


_FAIL_PROG = "for i in range(30): print('line%d' % i)\nimport sys; sys.exit(3)"
_SLOW_PROG = (
    "import os, time\n"
    "end = time.time() + 120\n"
    "while not os.path.exists('go') and time.time() < end:\n"
    "    time.sleep(0.1)\n"
)


class _GoOnFailed(io.StringIO):
    """Stdout that lets the slow job end once the failed one has its line."""

    def __init__(self, go):
        super().__init__()
        self._go = go

    def write(self, text):
        if " FAILED" in text:
            self._go.touch()
        return super().write(text)


class WaitManyTest(unittest.TestCase):
    def test_bl45_t1_two_done(self):
        with temp_dir(prefix="pl-test-bl45-t1-") as tmp:
            id1 = jobs.start(
                tmp, [sys.executable, "-c", "print('a')"], tag="t1a"
            )
            id2 = jobs.start(
                tmp, [sys.executable, "-c", "print('b')"], tag="t1b"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    ["wait", id1, id2, "--root", tmp, "--poll", "0.2"]
                )
            self.assertEqual(code, 0)
            lines = out.getvalue().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(
                any(line.startswith(id1 + " DONE") for line in lines),
                out.getvalue(),
            )
            self.assertTrue(
                any(line.startswith(id2 + " DONE") for line in lines),
                out.getvalue(),
            )

    def test_bl45_t2_fail_fast_first(self):
        with temp_dir(prefix="pl-test-bl45-t2-") as tmp:
            slow_id = jobs.start(
                tmp, [sys.executable, "-c", _SLOW_PROG], tag="t2slow"
            )
            fail_id = jobs.start(
                tmp, [sys.executable, "-c", _FAIL_PROG], tag="t2fail"
            )
            out, err = _GoOnFailed(Path(tmp) / "go"), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    ["wait", slow_id, fail_id, "--root", tmp, "--poll", "0.2"]
                )
            self.assertEqual(code, 1)
            lines = out.getvalue().splitlines()
            self.assertGreaterEqual(len(lines), 1)
            self.assertTrue(
                lines[0].startswith(fail_id + " FAILED"), out.getvalue()
            )
            self.assertIn(
                "--- last lines of %s output ---" % fail_id, err.getvalue()
            )

    def test_bl45_t3_unknown_among_good(self):
        with temp_dir(prefix="pl-test-bl45-t3-") as tmp:
            good_id = jobs.start(
                tmp, [sys.executable, "-c", "print('ok')"], tag="t3ok"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    ["wait", good_id, "nope", "--root", tmp, "--poll", "0.2"]
                )
            self.assertEqual(code, 2)
            self.assertIn(
                "packleader: error: nope: unknown job: nope", err.getvalue()
            )
            lines = out.getvalue().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith(good_id + " DONE"))

    def test_bl45_t4_duplicate_id(self):
        with temp_dir(prefix="pl-test-bl45-t4-") as tmp:
            job_id = jobs.start(
                tmp, [sys.executable, "-c", "print('ok')"], tag="t4ok"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    ["wait", job_id, job_id, "--root", tmp, "--poll", "0.2"]
                )
            self.assertEqual(code, 2)
            self.assertIn(
                "packleader: error: job %s given twice" % job_id,
                err.getvalue(),
            )
            self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
