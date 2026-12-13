"""BL-84c: the scheduled scan treats a job that only has stalled jobs as idle."""

import io
import os
import time
import unittest
from unittest import mock

from packleader import nag_scan
from tests.support import temp_dir
from tests.test_nag_scan import _nag_env, _transcript, _write


def _project(tmp, htmp):
    _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
    proj = os.path.join(htmp, ".claude", "projects", "proj-a")
    os.makedirs(proj)
    _transcript(os.path.join(proj, "s1.jsonl"), tmp, time.time() - 3600)
    os.makedirs(os.path.join(tmp, ".packleader", "jobs"))


def _scan(htmp, ongoing):
    out = io.StringIO()
    with mock.patch("packleader.status.collect", return_value={"ongoing": ongoing}):
        with _nag_env():
            nag_scan.run_scan(htmp, out=out)
    return out.getvalue()


class ScanStalledTest(unittest.TestCase):
    def test_bl84c_t1_only_stalled_jobs_count_as_idle(self):
        with temp_dir(prefix="pl-test-scan-stall-") as tmp:
            with temp_dir(prefix="pl-test-scan-stallh-") as htmp:
                _project(tmp, htmp)
                text = _scan(htmp, [{"id": "j1", "stalled": True, "quiet_min": 15}])
                self.assertTrue(text.startswith("IDLE proj-a "), text)

    def test_bl84c_t2_one_moving_job_keeps_scan_quiet(self):
        with temp_dir(prefix="pl-test-scan-stall2-") as tmp:
            with temp_dir(prefix="pl-test-scan-stall2h-") as htmp:
                _project(tmp, htmp)
                text = _scan(
                    htmp,
                    [{"id": "j1", "stalled": True}, {"id": "j2", "stalled": False}],
                )
                self.assertEqual(text, "NONE\n")


if __name__ == "__main__":
    unittest.main()
