"""`pl job list` (BL-113a, tests T1-T4)."""

import contextlib
import io
import unittest

from packleader import cli, jobs
from tests.support import temp_dir
from tests.test_status import _mk_done, _mk_running


def _run(*argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return (code, out.getvalue(), err.getvalue())


class JobListTest(unittest.TestCase):
    def test_bl113a_t1_listing(self):
        with temp_dir(prefix="pl-test-bl113a-t1-") as tmp:
            _mk_done(tmp, "j20261201-100000-build", rc=3)
            _mk_running(tmp, "j20261201-110000-test")
            ((host, items, problem),) = jobs.listing(tmp)
            self.assertEqual((host, problem), (None, ""))
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0][:3], ("j20261201-100000-build", "DONE", 3))
            self.assertEqual(items[1][:2], ("j20261201-110000-test", "RUNNING"))
            self.assertIsNone(items[1][2])

    def test_bl113a_t2_list(self):
        with temp_dir(prefix="pl-test-bl113a-t2-") as tmp:
            _mk_done(tmp, "j20261201-100000-build", rc=3)
            _mk_running(tmp, "j20261201-110000-test")
            code, out, err = _run("job", "list", "--root", tmp)
            self.assertEqual(code, 0)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith("j20261201-100000-build DONE rc=3 "))
            self.assertTrue(lines[1].startswith("j20261201-110000-test RUNNING rc=- "))

    def test_bl113a_t3_running(self):
        with temp_dir(prefix="pl-test-bl113a-t3-") as tmp:
            _mk_done(tmp, "j20261201-100000-build", rc=3)
            _mk_running(tmp, "j20261201-110000-test")
            code, out, err = _run("job", "list", "--root", tmp, "--running")
            self.assertEqual(code, 0)
            self.assertIn("j20261201-110000-test", out)
            self.assertNotIn("j20261201-100000-build", out)

    def test_bl113a_t4_empty(self):
        with temp_dir(prefix="pl-test-bl113a-t4-") as tmp:
            code, out, err = _run("job", "list", "--root", tmp)
            self.assertEqual(code, 0)
            self.assertEqual(out, "no jobs\n")


if __name__ == "__main__":
    unittest.main()
