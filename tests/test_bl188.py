"""BL-188: `pl wait --silent-min N` ends when job output stops growing."""

import contextlib
import io
import sys
import unittest
from unittest import mock

from packleader import cli, jobs
from tests.support import temp_dir


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class SilentWaitTest(unittest.TestCase):
    def test_bl188_t1_one_silent_job(self):
        with temp_dir(prefix="pl-test-bl188-t1-") as tmp:
            job_id = jobs.start(
                tmp,
                [sys.executable, "-c", "import time; time.sleep(60)"],
                tag="t1",
            )
            try:
                code, out, err = _run(
                    [
                        "wait",
                        job_id,
                        "--root",
                        tmp,
                        "--poll",
                        "0.2",
                        "--silent-min",
                        "0.01",
                    ]
                )
                self.assertEqual(code, 3)
                self.assertIn("SILENT", out)
                self.assertEqual(jobs.state(tmp, job_id).name, "RUNNING")
            finally:
                _run(["job", "stop", job_id, "--root", tmp])

    def test_bl188_t2_value_reaches_every_wait(self):
        kept = []

        def fake(root, job_id, **kwargs):
            kept.append((job_id, kwargs["silent_min"]))
            yield jobs.Event("DONE", "DONE 10:00 rc=0")

        with mock.patch.object(jobs, "watch", fake):
            code_a, _, _ = _run(["wait", "a"])
            self.assertEqual(code_a, 0)
            code_bc, _, _ = _run(["wait", "b", "c", "--silent-min", "15"])
            self.assertEqual(code_bc, 0)
        self.assertEqual(
            sorted(kept),
            [("a", float("inf")), ("b", 15.0), ("c", 15.0)],
        )

    def test_bl188_t3_bad_value(self):
        for value in ("0", "-1", "nan"):
            with self.subTest(value=value):
                code, out, err = _run(
                    ["wait", "a", "--silent-min=%s" % value]
                )
                self.assertEqual(code, 2)
                self.assertIn("--silent-min must be > 0", err)


if __name__ == "__main__":
    unittest.main()
