"""Stall watchdog slice BL-84b: quiet running jobs (T1-T5)."""

import io
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs, nag, status
from tests.support import temp_dir


def _write_job(tmp, job_id, started, host=None):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    payload = {"argv": ["echo", "hi"], "cwd": None, "started": float(started)}
    if host is not None:
        payload["host"] = host
    with open(jobs_dir / (job_id + ".json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle)


def _mk_running(tmp, job_id, started, host=None):
    _write_job(tmp, job_id, started, host=host)
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    with open(jobs_dir / (job_id + ".pid"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("%d\n" % os.getpid())


def _write_backlog(tmp):
    with open(os.path.join(tmp, "BACKLOG.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("- [ ] alpha | pl | P2 | lean\n")


def _nag_out(tmp, home):
    payload = {"session_id": "s1", "cwd": tmp}
    stream = io.StringIO(json.dumps(payload))
    out = io.StringIO()
    with mock.patch.dict(os.environ):
        os.environ.pop("PACKLEADER_BACKLOG", None)
        os.environ.pop("PACKLEADER_NO_NAG", None)
        nag.run(stream, home=home, out=out)
    return out.getvalue()


class StallTest(unittest.TestCase):
    def test_bl84b_t1_collect_marks_quiet_running_job_stalled(self):
        with temp_dir() as tmp:
            job_id = "j1-20261213-000000-tag"
            _mk_running(tmp, job_id, time.time() - 15 * 60)
            ongoing = status.collect(tmp, peek=True)["ongoing"]
            self.assertEqual(len(ongoing), 1)
            self.assertTrue(ongoing[0]["stalled"])
            self.assertIn(ongoing[0]["quiet_min"], (15, 16))

    def test_bl84b_t2_recent_output_is_not_stalled(self):
        with temp_dir() as tmp:
            job_id = "j1-20261213-000000-tag"
            _mk_running(tmp, job_id, time.time() - 15 * 60)
            out_path = Path(tmp) / ".packleader" / "jobs" / (job_id + ".out")
            with open(out_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("hello\n")
            stamp = time.time() - 60
            os.utime(out_path, (stamp, stamp))
            job_id2 = "j2-20261213-000000-tag"
            _mk_running(tmp, job_id2, time.time() - 2 * 60)
            ongoing = status.collect(tmp, peek=True)["ongoing"]
            by_id = {item["id"]: item for item in ongoing}
            self.assertFalse(by_id[job_id]["stalled"])
            self.assertFalse(by_id[job_id2]["stalled"])
            self.assertIn(by_id[job_id]["quiet_min"], (1, 2))

    def test_bl84b_t3_render_and_nag_for_stalled_job(self):
        with temp_dir() as tmp:
            job_id = "j1-20261213-000000-tag"
            _mk_running(tmp, job_id, time.time() - 15 * 60)
            _write_backlog(tmp)
            text = status.render(status.collect(tmp, peek=True))
            job_lines = [line for line in text.splitlines() if job_id in line]
            self.assertEqual(len(job_lines), 1)
            self.assertIn("quiet", job_lines[0])
            self.assertIn("min, check it", job_lines[0])
            with temp_dir() as home:
                raw = _nag_out(tmp, home)
            lines = raw.splitlines()
            self.assertEqual(len(lines), 1)
            reason = json.loads(lines[0])["reason"]
            self.assertTrue(reason.startswith("Packleader: a job looks stalled"))
            self.assertIn("Stalled job %s: no output for" % job_id, reason)
            self.assertIn("- alpha", reason)

    def test_bl84b_t4_one_moving_job_parallel_block(self):
        with temp_dir() as tmp:
            stalled_id = "j1-20261213-000000-aaa"
            moving_id = "j2-20261213-000000-bbb"
            _mk_running(tmp, stalled_id, time.time() - 15 * 60)
            _mk_running(tmp, moving_id, time.time() - 2 * 60)
            _write_backlog(tmp)
            ongoing = status.collect(tmp, peek=True)["ongoing"]
            self.assertEqual([item["id"] for item in ongoing], [stalled_id, moving_id])
            self.assertEqual([item["stalled"] for item in ongoing], [True, False])
            with temp_dir() as home:
                raw = _nag_out(tmp, home)
            lines = raw.splitlines()
            self.assertEqual(len(lines), 1)
            reason = json.loads(lines[0])["reason"]
            self.assertTrue(
                reason.startswith(
                    "Packleader: a job or background task is running"
                )
            )

    def test_bl84b_t5_host_job_never_stalled_and_reason_default(self):
        with temp_dir() as tmp:
            job_id = "j1-20261213-000000-tag"
            _write_job(tmp, job_id, time.time() - 15 * 60, host="box")
            with mock.patch(
                "packleader.jobs.state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                ongoing = status.collect(tmp, peek=True)["ongoing"]
            self.assertEqual(len(ongoing), 1)
            self.assertFalse(ongoing[0]["stalled"])
            self.assertIsNone(ongoing[0]["quiet_min"])
            self.assertEqual(
                nag._reason("B.md", ["BL-1 x"]), nag._reason("B.md", ["BL-1 x"], ())
            )
            self.assertTrue(
                nag._reason("B.md", ["BL-1 x"]).splitlines()[0].startswith(
                    "Packleader: no job or background task is running"
                )
            )


if __name__ == "__main__":
    unittest.main()
