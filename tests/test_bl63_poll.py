"""BL-63: --poll must be a finite number > 0 (watch, wait, round)."""

import contextlib
import io
import unittest
from unittest import mock

from packleader import cli
from tests.support import temp_dir


def _run(argv):
    """Run the CLI with captured output; return (code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class Bl63WaitPollTest(unittest.TestCase):
    def test_bl63_t1_wait(self):
        with temp_dir(prefix="pl-test-bl63-t1-") as tmp:
            for value in ("0", "-1", "nan", "inf"):
                with mock.patch.object(cli.jobs, "watch") as watch_mock:
                    code, out, err = _run(
                        ["wait", "job-x", "--root", tmp,
                         "--poll", value]
                    )
                self.assertEqual(code, 2, value)
                self.assertIn("--poll must be > 0", err, value)
                watch_mock.assert_not_called()


class Bl63WatchPollTest(unittest.TestCase):
    def test_bl63_t2_watch(self):
        with temp_dir(prefix="pl-test-bl63-t2-") as tmp:
            for value in ("0", "-1", "nan", "inf"):
                with mock.patch.object(cli.jobs, "watch") as watch_mock:
                    code, out, err = _run(
                        ["watch", "job-x", "--root", tmp,
                         "--poll", value]
                    )
                self.assertEqual(code, 2, value)
                self.assertIn("--poll must be > 0", err, value)
                watch_mock.assert_not_called()


class Bl63RoundPollTest(unittest.TestCase):
    def test_bl63_t3_round(self):
        with temp_dir(prefix="pl-test-bl63-t3-") as tmp:
            for value in ("nan", "inf"):
                code, out, err = _run(
                    ["round", tmp, "-m", "x", "--root", tmp,
                     "--poll", value]
                )
                self.assertEqual(code, 2, value)
                self.assertIn("--poll must be > 0", err, value)


if __name__ == "__main__":
    unittest.main()
