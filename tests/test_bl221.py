"""BL-221: a job that ends badly says why."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import _jobrun
from packleader.agents import fallback, template
from tests.support import temp_dir
from tests.test_bl136d import DATA


class RunnerStoppedTest(unittest.TestCase):
    def test_an_interrupted_runner_records_the_end(self):
        with temp_dir(prefix="pl-test-bl221-") as tmp:
            jobs_dir = Path(tmp) / ".packleader" / "jobs"
            jobs_dir.mkdir(parents=True)
            command = [sys.executable, "-c", "pass", "bl221"]
            (jobs_dir / "j1.json").write_text(
                json.dumps({"argv": command, "cwd": tmp, "started": 0.0}), encoding="utf-8"
            )
            real = _jobrun.subprocess.run

            def run(args, *rest, **kwargs):
                if args == command:
                    raise KeyboardInterrupt
                return real(args, *rest, **kwargs)

            with mock.patch.object(_jobrun.subprocess, "run", side_effect=run):
                try:
                    code = _jobrun.main([str(jobs_dir), "j1"])
                except BaseException as exc:
                    self.fail("the runner raised %s" % type(exc).__name__)
            self.assertEqual(code, 0)
            self.assertEqual((jobs_dir / "j1.rc").read_text(encoding="utf-8").strip(), "130")
            self.assertTrue((jobs_dir / "j1.done").exists())
            self.assertIn(
                "job runner stopped by KeyboardInterrupt",
                (jobs_dir / "j1.out").read_text(encoding="utf-8"),
            )


class DiedReasonTest(unittest.TestCase):
    def test_the_failure_names_the_reason_and_the_output(self):
        ended = mock.Mock(
            job_id="j7", state="DIED", rc=None, timed_out=False, stopped_by=None, detail="no process", slept_s=0.0
        )
        with mock.patch.object(template, "run_and_wait", return_value=ended):
            with mock.patch.object(fallback.jobs, "output", return_value=""):
                res = fallback.run_role("root", DATA, "implementer", "rw", workdir="/w", prompt="p")
        self.assertEqual(res.outcome, "FAILED")
        self.assertIn("a failed (state DIED, rc None)", res.detail)
        self.assertIn("no exit code (no process)", res.detail)
        self.assertIn(".packleader/jobs/j7.out", res.detail)

    def test_the_wait_passes_the_reason_on(self):
        state = mock.Mock(rc=None, detail="pid reused")
        state.name = "DIED"
        tpl = mock.Mock(timeout_s=60)
        with mock.patch.object(template, "run_agent", return_value="j8"):
            with mock.patch.object(template.jobs, "state", return_value=state):
                res = template.run_and_wait("root", tpl, "rw", workdir="/w", prompt="p")
        self.assertEqual(res.detail, "pid reused")


if __name__ == "__main__":
    unittest.main()
