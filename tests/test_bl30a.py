"""BL-30a quick fixes: hint, PATH order, failure tail, self-ignoring jobs dir."""

import contextlib
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, config, jobs
from tests.support import temp_dir


def _wait_state(root, job_id, names=("DONE", "DIED"), timeout=30.0):
    deadline = time.time() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name in names:
            return current
        if time.time() >= deadline:
            raise AssertionError(
                "timed out waiting for %s, last=%r" % (names, current)
            )
        time.sleep(0.1)


_FAIL_PROG = "for i in range(30): print('line%d' % i)\nimport sys; sys.exit(3)"


class HintTest(unittest.TestCase):
    def test_bl30a_t1_hint(self):
        with temp_dir(prefix="pl-test-bl30a-t1-") as tmp:
            loaded = config.load(tmp)
        self.assertEqual(len(loaded.errors), 1)
        self.assertTrue(
            loaded.errors[0].endswith(
                ": not found (create .packleader/product.toml first)"
            )
        )


class ResolveBareTest(unittest.TestCase):
    def test_bl30a_t2_resolve_bare(self):
        with mock.patch.object(
            jobs.shutil, "which", return_value="/full/prog"
        ) as which:
            self.assertEqual(jobs._resolve_bare("prog", "/bin"), "/full/prog")
            which.assert_called_once_with("prog", path="/bin")
        with mock.patch.object(jobs.shutil, "which") as which:
            self.assertEqual(jobs._resolve_bare("a/prog", "/bin"), "a/prog")
            self.assertEqual(jobs._resolve_bare("a\\prog", "/bin"), "a\\prog")
            which.assert_not_called()
        with mock.patch.object(jobs.shutil, "which", return_value=None) as which:
            self.assertEqual(jobs._resolve_bare("prog", "/bin"), "prog")
            which.assert_called_once_with("prog", path="/bin")

    @unittest.skipUnless(os.name == "nt", "Windows PATH resolution")
    def test_bl30a_t2_nt_argv(self):
        prog = os.path.splitext(os.path.basename(sys.executable))[0]
        with temp_dir(prefix="pl-test-bl30a-t2-") as tmp:
            job_id = jobs.start(tmp, [prog, "-c", "print(1)"], tag="t2nt")
            try:
                with open(
                    Path(tmp) / ".packleader" / "jobs" / (job_id + ".json"),
                    encoding="utf-8",
                ) as handle:
                    stored = json.load(handle)
                self.assertTrue(os.path.isabs(stored["argv"][0]), stored["argv"])
            finally:
                _wait_state(tmp, job_id)


class FailureTailTest(unittest.TestCase):
    def test_bl30a_t3_wait_tail(self):
        with temp_dir(prefix="pl-test-bl30a-t3-") as tmp:
            job_id = jobs.start(
                tmp, [sys.executable, "-c", _FAIL_PROG], tag="t3fail"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["wait", job_id, "--root", tmp, "--poll", "0.2"])
            self.assertEqual(code, 1)
            err_lines = err.getvalue().splitlines()
            self.assertIn("--- last lines of %s output ---" % job_id, err_lines)
            self.assertIn("line29", err_lines)
            self.assertIn("line10", err_lines)
            self.assertNotIn("line9", err_lines)

            ok_id = jobs.start(
                tmp, [sys.executable, "-c", "print('ok')"], tag="t3ok"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["wait", ok_id, "--root", tmp, "--poll", "0.2"])
            self.assertEqual(code, 0)
            self.assertNotIn("last lines of", err.getvalue())

    def test_bl30a_t3_watch_tail(self):
        with temp_dir(prefix="pl-test-bl30a-t3w-") as tmp:
            job_id = jobs.start(
                tmp, [sys.executable, "-c", _FAIL_PROG], tag="t3wfail"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["watch", job_id, "--root", tmp, "--poll", "0.2"])
            self.assertEqual(code, 1)
            err_lines = err.getvalue().splitlines()
            self.assertIn("--- last lines of %s output ---" % job_id, err_lines)
            self.assertIn("line29", err_lines)
            self.assertIn("line10", err_lines)
            self.assertNotIn("line9", err_lines)


class JobsDirIgnoreTest(unittest.TestCase):
    def test_bl30a_t4_gitignore(self):
        with temp_dir(prefix="pl-test-bl30a-t4-") as tmp:
            jobs.start(tmp, [sys.executable, "-c", "pass"], tag="t4a")
            ignore = Path(tmp) / ".packleader" / "jobs" / ".gitignore"
            self.assertTrue(ignore.is_file())
            self.assertEqual(ignore.read_text(encoding="utf-8"), "*\n")
            ignore.write_text("keep\n", encoding="utf-8")
            jobs.start(tmp, [sys.executable, "-c", "pass"], tag="t4b")
            self.assertEqual(ignore.read_text(encoding="utf-8"), "keep\n")
