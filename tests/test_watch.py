"""Watch events (B2 item A2, tests T4-T5)."""

import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from tests.support import temp_dir


def _mk_job(tmp, job_id="j-watch-1", out=b""):
    jobs_dir = Path(tmp) / ".packleader" / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    (jobs_dir / (job_id + ".json")).write_text(
        json.dumps(
            {
                "argv": ["x"],
                "cwd": None,
                "started": time.time(),
            }
        ),
        encoding="utf-8",
    )
    (jobs_dir / (job_id + ".out")).write_bytes(out)
    return job_id


class WatchBranchesTest(unittest.TestCase):
    def test_b2_t4_watch_branches(self):
        with temp_dir(prefix="pl-test-watch-t4-") as tmp:
            job_id = _mk_job(tmp, out=b"Error: usage limit reached\n")
            sleeps = []
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: sleeps.append(s),
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("usage limit", events[0].line)
            self.assertTrue(events[0].line.startswith("FAILED "))

            job_id = _mk_job(tmp, "j-t4-noreport", out=b"ok\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")
            self.assertIn("ended without r.md", events[0].line)

            (Path(tmp) / "r.md").write_text("done\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")
            self.assertIn("rc=0", events[0].line)

            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "no process"),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")
            self.assertIn("(no process)", events[0].line)

            (Path(tmp) / "r.md").unlink()
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "no process"),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(events[0].kind, "DIED")

            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, "j-t4-noreport", poll_s=60.0,
                        approval=lambda: True,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "APPROVAL")
            self.assertIn("waits on a prompt", events[0].line)

            job_fail = _mk_job(tmp, "j-t4-fail0", out=b"fatal: quota exceeded\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_fail, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")


class WatchSilentTest(unittest.TestCase):
    def test_b2_t5_silent_and_activity(self):
        with temp_dir(prefix="pl-test-watch-t5-") as tmp:
            job_id = _mk_job(tmp, out=b"")
            sleeps = []
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=1, silent_min=0.05,
                        sleep=lambda s: sleeps.append(s),
                    )
                )
            self.assertEqual([e.kind for e in events], ["ALIVE", "SILENT"])
            self.assertEqual(len(sleeps), 3)
            self.assertIn("out=0B", events[0].line)

            job_id = _mk_job(tmp, "j-t5-act", out=b"")
            calls = {"n": 0}
            states = [jobs.JobState("RUNNING", None, "")] * 9 + [
                jobs.JobState("DONE", 0, "")
            ]

            def _state(root, jid):
                idx = min(calls["n"], len(states) - 1)
                return states[idx]

            def _sleep(seconds):
                calls["n"] += 1
                act = Path(tmp) / "act"
                act.mkdir(parents=True, exist_ok=True)
                (act / "a.log").write_bytes(b"x" * calls["n"])
                if calls["n"] >= 10:
                    (Path(tmp) / ".packleader" / "jobs" / "j-t5-act.out").write_bytes(
                        b"finished\n"
                    )

            with mock.patch.object(jobs, "state", side_effect=_state):
                events = list(
                    jobs.watch(
                        tmp, "j-t5-act", poll_s=1, silent_min=0.05,
                        activity=("act/*.log",),
                        sleep=_sleep,
                    )
                )
            kinds = [e.kind for e in events]
            self.assertNotIn("SILENT", kinds)
            self.assertEqual(kinds[0], "ALIVE")
            self.assertEqual(kinds.count("ALIVE"), 1)
            self.assertEqual(kinds[-1], "DONE")
            self.assertIn("rc=0", events[-1].line)

            self.assertEqual(
                jobs.EXIT_CODES,
                {"DONE": 0, "FAILED": 1, "DIED": 2, "SILENT": 3,
                 "APPROVAL": 4, "STOPPED": 5, "LOST": 6},
            )


class B2T12WatchFixesTest(unittest.TestCase):
    def test_b2_t12_rc_stale_pattern(self):
        import os
        with temp_dir(prefix="pl-test-b2t12-") as tmp:
            job_id = _mk_job(tmp, "j-b2t12-rc3", out=b"ok\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 3, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "FAILED")
            self.assertIn("rc=3", events[0].line)
            self.assertEqual(jobs.EXIT_CODES[events[0].kind], 1)

            stale_id = _mk_job(tmp, "j-b2t12-stale", out=b"ok\n")
            started = json.loads(
                (Path(tmp) / ".packleader" / "jobs" / (stale_id + ".json")).read_text(
                    encoding="utf-8"
                )
            )["started"]
            report_path = Path(tmp) / "r.md"
            report_path.write_text("done\n", encoding="utf-8")
            os.utime(report_path, (started - 100, started - 100))
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, stale_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")
            self.assertIn("ended without", events[0].line)
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "no process"),
            ):
                events = list(
                    jobs.watch(
                        tmp, stale_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")
            self.assertNotIn("(no process)", events[0].line)

            report_path.write_text("done\n", encoding="utf-8")
            abs_report = str(Path(tmp) / "r.md")
            alive_id = _mk_job(tmp, "j-b2t12-alive", out=b"ok\n")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("RUNNING", None, ""),
            ):
                gen = jobs.watch(
                    tmp, alive_id, poll_s=60.0, report=abs_report,
                    activity=("",), sleep=lambda s: None,
                )
                first = next(gen)
                gen.close()
            self.assertEqual(first.kind, "ALIVE")


class Bl22bWatchTest(unittest.TestCase):
    def test_bl22b_t1_unreadable_started(self):
        with temp_dir(prefix="pl-test-bl22b-t1-") as tmp:
            job_id = _mk_job(tmp, "j-bl22b-t1")
            (Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")).write_text(
                "", encoding="utf-8"
            )
            (Path(tmp) / "r.md").write_text("done\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "never started"),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")

    def test_bl22b_t2_bad_rc_not_masked(self):
        with temp_dir(prefix="pl-test-bl22b-t2-") as tmp:
            job_id = _mk_job(tmp, "j-bl22b-t2")
            (Path(tmp) / "r.md").write_text("done\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DIED", None, "bad rc file"),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")
            self.assertIn("bad rc file", events[0].line)

    def test_bl22b_t3_fs_clock_behind(self):
        with temp_dir(prefix="pl-test-bl22b-t3-") as tmp:
            t = time.time()
            job_id = _mk_job(tmp, "j-bl22b-t3")
            jobs_json = Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
            os.utime(jobs_json, (t - 5, t - 5))
            report_path = Path(tmp) / "r.md"
            report_path.write_text("done\n", encoding="utf-8")
            os.utime(report_path, (t - 4, t - 4))
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")

    def test_bl22b_t4_coarse_mtime(self):
        with temp_dir(prefix="pl-test-bl22b-t4-") as tmp:
            t = time.time()
            job_id = _mk_job(tmp, "j-bl22b-t4")
            jobs_json = Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
            os.utime(jobs_json, (t, t))
            report_path = Path(tmp) / "r.md"
            report_path.write_text("done\n", encoding="utf-8")
            os.utime(report_path, (t - 1.5, t - 1.5))
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")

    def test_bl22b_t5_absolute_activity_glob(self):
        with temp_dir(prefix="pl-test-bl22b-t5-") as tmp:
            job_id = _mk_job(tmp, "j-bl22b-t5")
            logs = Path(tmp) / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            (logs / "a.log").write_text("start\n", encoding="utf-8")
            pattern = str(logs / "*.log")
            states = [jobs.JobState("RUNNING", None, "")] * 4 + [
                jobs.JobState("DONE", 0, "")
            ]
            calls = {"n": 0}

            def _sleep(seconds):
                calls["n"] += 1
                target = logs / "a.log"
                with open(target, "ab") as handle:
                    handle.write(b"x")
                mtime = target.stat().st_mtime + 1.0
                os.utime(target, (mtime, mtime))

            with mock.patch.object(jobs, "state", side_effect=states):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, silent_min=1.0,
                        activity=(pattern,),
                        sleep=_sleep,
                    )
                )
            kinds = [e.kind for e in events]
            self.assertNotIn("SILENT", kinds)
            self.assertEqual(kinds[-1], "DONE")

    def test_bl22b_t6_absolute_report_glob(self):
        with temp_dir(prefix="pl-test-bl22b-t6-") as tmp:
            job_id = _mk_job(tmp, "j-bl22b-t6")
            out_dir = Path(tmp) / "out"
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "r1.md").write_text("done\n", encoding="utf-8")
            report = str(out_dir / "*.md")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report=report,
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")

    def test_bl22b_t8_plain_report_guard(self):
        with temp_dir(prefix="pl-test-bl22b-t8-") as tmp:
            job_id = _mk_job(tmp, "j-bl22b-t8")
            (Path(tmp) / "r.md").write_text("done\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")

            (Path(tmp) / "r[1].md").write_text("done\n", encoding="utf-8")
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r[1].md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DONE")

            (Path(tmp) / "r.md").unlink()
            with mock.patch.object(
                jobs, "state",
                return_value=jobs.JobState("DONE", 0, ""),
            ):
                events = list(
                    jobs.watch(
                        tmp, job_id, poll_s=60.0, report="r.md",
                        sleep=lambda s: None,
                    )
                )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kind, "DIED")
            self.assertIn("ended without r.md", events[0].line)


if __name__ == "__main__":
    unittest.main()
