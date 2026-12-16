"""BL-102: a stopped job never records an exit code."""

import sys
import unittest

from packleader import _jobrun
from tests.support import temp_dir
from tests.test_jobs import _write_json


class Bl102Test(unittest.TestCase):
    def test_bl102_t1_stopped_job_writes_no_rc(self):
        with temp_dir(prefix="pl-test-bl102-t1-") as tmp:
            jobs_dir = _write_json(
                tmp,
                "j1",
                argv=[sys.executable, "-c", "import sys; sys.exit(1)"],
            )
            with open(
                jobs_dir / "j1.stopped", "w", encoding="utf-8", newline="\n"
            ) as handle:
                handle.write("1.0\n")
            self.assertEqual(_jobrun.main([str(jobs_dir), "j1"]), 0)
            self.assertFalse((jobs_dir / "j1.rc").exists())
            self.assertFalse((jobs_dir / "j1.done").exists())
            self.assertTrue((jobs_dir / "j1.out").exists())

    def test_bl102_t2_marker_decides(self):
        with temp_dir(prefix="pl-test-bl102-t2-") as tmp:
            jobs_dir = _write_json(
                tmp,
                "j2",
                argv=[sys.executable, "-c", "import sys; sys.exit(3)"],
            )
            self.assertEqual(_jobrun.main([str(jobs_dir), "j2"]), 0)
            self.assertEqual(
                (jobs_dir / "j2.rc").read_text(encoding="utf-8"), "3\n"
            )
            self.assertTrue((jobs_dir / "j2.done").exists())
            jobs_dir = _write_json(
                tmp, "j3", argv=[sys.executable, "-c", "pass"]
            )
            with open(
                jobs_dir / "j3.stopped", "w", encoding="utf-8", newline="\n"
            ) as handle:
                handle.write("1.0\n")
            self.assertEqual(_jobrun.main([str(jobs_dir), "j3"]), 0)
            names = {
                p.name for p in jobs_dir.iterdir() if p.name.startswith("j3.")
            }
            self.assertIn("j3.out", names)
            self.assertIn("j3.stopped", names)
            self.assertNotIn("j3.rc", names)
            self.assertNotIn("j3.done", names)


if __name__ == "__main__":
    unittest.main()
