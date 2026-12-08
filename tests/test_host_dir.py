"""Host-dir job tests (B6a-2d, T1-T3)."""

import glob
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stderr

from packleader import cli
from packleader import jobs
from tests.support import temp_dir
from tests.test_remote_win import _FakeCwd, FAKE_HOST


def _wait_state(root, job_id, timeout=60.0):
    deadline = time.time() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name != "RUNNING":
            return current
        if time.time() >= deadline:
            raise AssertionError("job %s still RUNNING after %s s" % (job_id, timeout))
        time.sleep(0.5)


@unittest.skipUnless(os.name == "nt", "needs PowerShell")
class HostDirTest(unittest.TestCase):
    def test_b6a2d_t1_start_output_json(self):
        with _FakeCwd(self) as login:
            with temp_dir() as hd:
                with temp_dir() as root:
                    job_id = jobs.start(
                        root,
                        [sys.executable, "-c", "print('hd')"],
                        tag="b6a2d",
                        host=FAKE_HOST,
                        host_dir=hd,
                    )
                    current = _wait_state(root, job_id)
                    self.assertEqual(current.name, "DONE")
                    self.assertEqual(current.rc, 0)
                    self.assertTrue(
                        os.path.isfile(os.path.join(hd, job_id + ".cmd"))
                    )
                    self.assertTrue(
                        os.path.isfile(os.path.join(hd, job_id + ".out"))
                    )
                    self.assertFalse(
                        os.path.exists(
                            os.path.join(login, ".packleader", "jobs")
                        )
                    )
                    self.assertIn("hd", jobs.output(root, job_id))
                    with open(
                        os.path.join(
                            root, ".packleader", "jobs", job_id + ".json"
                        ),
                        encoding="utf-8",
                    ) as handle:
                        data = json.load(handle)
                    self.assertEqual(data.get("host_dir"), hd)

    def test_b6a2d_t2_bad_host_dir(self):
        bad_values = ["rel\\dir", "C:\\a'b", "C:\\a$b", "C:\\a%b"]
        with _FakeCwd(self):
            for bad in bad_values:
                with temp_dir() as root:
                    with self.assertRaises(jobs.JobError) as ctx:
                        jobs.start(
                            root,
                            [sys.executable, "-c", "print(1)"],
                            tag="b6a2d",
                            host=FAKE_HOST,
                            host_dir=bad,
                        )
                    self.assertTrue(
                        str(ctx.exception).startswith("unsupported host dir")
                    )
                    jobs_dir = os.path.join(root, ".packleader", "jobs")
                    self.assertEqual(
                        glob.glob(os.path.join(jobs_dir, "*.json")), []
                    )

    def test_b6a2d_t3_host_dir_needs_host(self):
        with _FakeCwd(self):
            with temp_dir() as root:
                with self.assertRaises(jobs.JobError) as ctx:
                    jobs.start(root, ["x"], host_dir="C:\\x")
                self.assertEqual(
                    str(ctx.exception), "host_dir needs host"
                )
            with temp_dir() as root2:
                buf = io.StringIO()
                with redirect_stderr(buf):
                    with self.assertRaises(SystemExit) as ctx2:
                        cli.main(
                            [
                                "job",
                                "start",
                                "--root",
                                root2,
                                "--host-dir",
                                "C:\\x",
                                "--",
                                "x",
                            ]
                        )
                self.assertEqual(ctx2.exception.code, 2)
                self.assertIn("--host-dir needs --host", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
