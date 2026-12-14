"""Host-job stall marking through the `.out` mirror mtime (BL-84d, T1-T4)."""

import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from packleader import remote_posix
from packleader import remote_win
from packleader import status
from tests.support import temp_dir


def _host_job(tmp, job_id):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "argv": ["x"],
        "cwd": None,
        "started": time.time() - 7200,
        "host": "fakehost",
    }
    with open(
        str(jobs_dir / (job_id + ".json")),
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        json.dump(payload, handle)
    return jobs_dir


def _collect_host(tmp, job_id):
    def _fake_state(root, name):
        return jobs.JobState("RUNNING", None, "")

    with mock.patch.object(jobs, "state", side_effect=_fake_state):
        data = status.collect(tmp)
    for item in data["ongoing"]:
        if item["id"] == job_id:
            return item
    raise AssertionError("host job %s missing from ongoing" % job_id)


class FetchKeepsTimeTest(unittest.TestCase):
    def test_bl84d_t1_fetch_out_keeps_time(self):
        seen = []

        def _fake_run(alias, argv, input=None):
            seen.append(list(argv))
            return ""

        with mock.patch.object(remote_win, "_run", side_effect=_fake_run):
            remote_win.fetch_out("h", "j1", "x.out")
            out_argv = seen[-1]
            remote_win.fetch("h", "j1.json", "x.json")
            plain_argv = seen[-1]
            remote_posix.fetch_out("h", "j1", "x.out")
            posix_argv = seen[-1]
        self.assertIn("-p", out_argv)
        self.assertEqual(out_argv[len(remote_win.scp_argv())], "-p")
        self.assertNotIn("-p", plain_argv)
        self.assertIn("-p", posix_argv)
        self.assertEqual(posix_argv[len(remote_win.scp_argv())], "-p")


class OldMirrorStalledTest(unittest.TestCase):
    def test_bl84d_t2_old_mirror_is_stalled(self):
        with temp_dir(prefix="pl-test-bl84d-t2-") as tmp:
            job_id = "j20261208-100000-h"
            jobs_dir = _host_job(tmp, job_id)
            mirror = jobs_dir / (job_id + ".out")
            with open(
                str(mirror), "w", encoding="utf-8", newline="\n"
            ) as handle:
                handle.write("old output\n")
            old = time.time() - 30 * 60
            os.utime(str(mirror), (old, old))
            item = _collect_host(tmp, job_id)
            self.assertTrue(item["stalled"])
            self.assertGreaterEqual(item["quiet_min"], 29)
            self.assertLessEqual(item["quiet_min"], 31)


class FreshOrMissingMirrorTest(unittest.TestCase):
    def test_bl84d_t3_fresh_or_missing_mirror(self):
        with temp_dir(prefix="pl-test-bl84d-t3-") as tmp:
            job_id = "j20261208-100000-h"
            jobs_dir = _host_job(tmp, job_id)
            mirror = jobs_dir / (job_id + ".out")
            with open(
                str(mirror), "w", encoding="utf-8", newline="\n"
            ) as handle:
                handle.write("fresh\n")
            item = _collect_host(tmp, job_id)
            self.assertFalse(item["stalled"])
            self.assertEqual(item["quiet_min"], 0)
            os.unlink(str(mirror))
            item = _collect_host(tmp, job_id)
            self.assertFalse(item["stalled"])
            self.assertIsNone(item["quiet_min"])


class ScpKeepsRemoteMtimeTest(unittest.TestCase):
    def test_bl84d_t4_scp_keeps_remote_mtime_through_fake(self):
        with temp_dir(prefix="pl-test-bl84d-t4-") as tmp:
            src_dir = os.path.join(tmp, "src")
            os.mkdir(src_dir)
            src = os.path.join(src_dir, "j1.out")
            with open(src, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("remote output\n")
            old = time.time() - 3600
            os.utime(src, (old, old))
            fake_path = str(
                Path(__file__).resolve().parent / "fake_ssh.py"
            )
            env_value = json.dumps([sys.executable, fake_path, "scp"])
            old_scp = os.environ.get("PACKLEADER_SCP")
            os.environ["PACKLEADER_SCP"] = env_value
            try:
                dst_keep = os.path.join(tmp, "keep.out")
                remote_win.fetch(
                    "fakehost", "j1.out", dst_keep, host_dir=src_dir,
                    keep_time=True,
                )
                self.assertLess(
                    abs(
                        os.stat(dst_keep).st_mtime
                        - os.stat(src).st_mtime
                    ),
                    5,
                )
                dst_plain = os.path.join(tmp, "plain.out")
                remote_win.fetch(
                    "fakehost", "j1.out", dst_plain, host_dir=src_dir,
                )
                self.assertLess(
                    abs(os.stat(dst_plain).st_mtime - time.time()), 60,
                )
            finally:
                if old_scp is None:
                    os.environ.pop("PACKLEADER_SCP", None)
                else:
                    os.environ["PACKLEADER_SCP"] = old_scp


if __name__ == "__main__":
    unittest.main()
