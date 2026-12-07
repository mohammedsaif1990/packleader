"""Retrying temp-dir helper tests (BL-26, T1-T2)."""

import io
import os
import shutil
import sys
import threading
import unittest
from unittest import mock

from tests.support import temp_dir


class TempDirTest(unittest.TestCase):
    def test_bl26_t1_dir_exists_str_then_gone(self):
        with temp_dir(prefix="pl-test-bl26-") as path:
            self.assertIsInstance(path, str)
            self.assertTrue(os.path.isdir(path))
        self.assertFalse(os.path.exists(path))

    @unittest.skipUnless(os.name == "nt", "Windows open-handle retry")
    def test_bl26_t1_windows_open_handle_retried(self):
        with temp_dir(prefix="pl-test-bl26-") as path:
            probe = os.path.join(path, "locked.txt")
            kept = open(probe, "w", encoding="utf-8")
            kept.write("x\n")
            kept.flush()
            timer = threading.Timer(1.0, kept.close)
            timer.start()
        timer.join()
        self.assertFalse(os.path.exists(path))

    def test_bl26_t2_cleanup_failure_warns(self):
        with mock.patch.object(shutil, "rmtree", return_value=None):
            captured = io.StringIO()
            with mock.patch.object(sys, "stderr", captured):
                with temp_dir(prefix="pl-test-bl26-", tries=2, delay=0) as path:
                    self.assertTrue(os.path.isdir(path))
        self.assertIn("could not remove", captured.getvalue())
        self.assertIn(path, captured.getvalue())
        self.assertTrue(os.path.isdir(path))
        shutil.rmtree(path, ignore_errors=True)
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
