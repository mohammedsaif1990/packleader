"""A job that started another one is silent only when that one is too (BL-198)."""

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs, status
from tests.support import temp_dir

OUTER = "j20260101-100000-implement"
INNER = "j20260101-100001-implementer"
RUNNING = jobs.JobState("RUNNING", None, "")


def _record(root, job_id, cwd, parent=None, age_s=0):
    folder = Path(root) / ".packleader" / "jobs"
    folder.mkdir(parents=True, exist_ok=True)
    data = {"argv": ["x"], "cwd": str(cwd), "started": time.time() - age_s}
    if parent is not None:
        data["parent"] = parent
    (folder / (job_id + ".json")).write_text(json.dumps(data), encoding="utf-8")
    out = folder / (job_id + ".out")
    out.write_bytes(b"")
    os.utime(out, (time.time() - age_s, time.time() - age_s))
    return out


def _worktree(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def _wait(root, on_sleep):
    count = [0]

    def sleep(_seconds):
        count[0] += 1
        on_sleep(count[0])

    with mock.patch.object(jobs, "state", return_value=RUNNING):
        events = list(jobs.watch(root, OUTER, poll_s=1, silent_min=0.05, sleep=sleep))
    return count[0], events[-1]


class T1ParentTest(unittest.TestCase):
    def test_bl198_t1_a_job_names_the_job_it_was_started_in(self):
        with temp_dir(prefix="pl-test-bl198-") as tmp:
            code = (
                "import sys; from packleader import jobs; "
                "print(jobs.start(sys.argv[1], [sys.executable, '-c', 'print(1)'], tag='in'))"
            )
            with mock.patch.dict(os.environ):
                os.environ.pop("PACKLEADER_JOB", None)
                outer = jobs.start(tmp, [sys.executable, "-c", code, tmp], tag="out")
            last = list(jobs.watch(tmp, outer, poll_s=0.1, silent_min=float("inf")))[-1]
            self.assertEqual(last.kind, "DONE", last.line)
            folder = Path(tmp) / ".packleader" / "jobs"
            inner = jobs.output(tmp, outer).strip()
            list(jobs.watch(tmp, inner, poll_s=0.1, silent_min=float("inf")))
            self.assertEqual(json.loads((folder / (inner + ".json")).read_text())["parent"], outer)
            self.assertNotIn("parent", json.loads((folder / (outer + ".json")).read_text()))


class T2WaitTest(unittest.TestCase):
    def test_bl198_t2_inner_log_and_changed_files_count(self):
        with temp_dir(prefix="pl-test-bl198-") as tmp:
            tree = _worktree(Path(tmp) / "tree")
            root = Path(tmp) / "root"
            (tree / "sub").mkdir()
            _record(root, OUTER, root)
            out = _record(root, INNER, tree / "sub", parent=OUTER)

            def work(n):
                if n <= 5:
                    (tree / "a.txt").write_text("x" * n, encoding="utf-8")
                elif n <= 10:
                    out.write_bytes(b"y" * n)

            polls, last = _wait(root, work)
            self.assertEqual(last.kind, "SILENT")
            self.assertEqual(polls, 13)
            self.assertTrue(
                last.line.endswith(
                    "nothing changed for 0.05 min in its log and its files, those of the jobs it started included"
                ),
                last.line,
            )

    def test_bl198_t3_other_jobs_and_the_project_folder_do_not_count(self):
        with temp_dir(prefix="pl-test-bl198-") as tmp:
            root = _worktree(Path(tmp) / "root")
            (root / "sub").mkdir()
            _record(root, OUTER, root)
            other = _record(root, INNER, root)
            _record(root, INNER + "-2", root / "sub", parent=OUTER)

            def work(n):
                other.write_bytes(b"y" * n)
                (root / "a.txt").write_text("x" * n, encoding="utf-8")

            polls, last = _wait(root, work)
            self.assertEqual((polls, last.kind), (3, "SILENT"))


class T4StatusTest(unittest.TestCase):
    def test_bl198_t4_status_does_not_call_it_stalled(self):
        with temp_dir(prefix="pl-test-bl198-") as tmp:
            tree = _worktree(Path(tmp) / "tree")
            root = Path(tmp) / "root"
            _record(root, OUTER, root, age_s=1800)
            _record(root, INNER, tree, parent=OUTER, age_s=1800)

            def stalled():
                with mock.patch.object(jobs, "states", return_value=[(None, {OUTER: RUNNING, INNER: RUNNING})]):
                    found = status.collect(root, peek=True)["ongoing"]
                return [item["stalled"] for item in found]

            self.assertEqual(stalled(), [True, True])
            (tree / "a.txt").write_text("x", encoding="utf-8")
            self.assertEqual(stalled(), [False, False])


if __name__ == "__main__":
    unittest.main()
