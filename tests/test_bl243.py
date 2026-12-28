"""BL-243: the scheduled idle scan opens no window on Windows."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, nag_scan


class NoWindowTest(unittest.TestCase):
    def _command(self, platform, *names):
        with tempfile.TemporaryDirectory() as tmp:
            for name in names:
                (Path(tmp) / name).write_bytes(b"")
            with mock.patch.object(nag_scan, "_platform", return_value=platform), \
                    mock.patch.object(nag_scan.sys, "executable", str(Path(tmp) / "python.exe")):
                return Path(nag_scan._scheduled_cmd()[0]).name

    def test_bl243_t1_the_task_runs_the_windowless_python(self):
        self.assertEqual(self._command("win32", "python.exe", "pythonw.exe"), "pythonw.exe")

    def test_bl243_t2_python_stays_without_a_windowless_one_or_off_windows(self):
        self.assertEqual(self._command("win32", "python.exe"), "python.exe")
        self.assertEqual(self._command("linux", "python.exe", "pythonw.exe"), "python.exe")

    def test_bl243_t3_the_balloon_opens_no_window(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(nag_scan, "_platform", return_value="win32"), \
                mock.patch.object(nag_scan.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                mock.patch.object(nag_scan.subprocess, "run", return_value=done) as run:
            nag_scan.notify("title", "text")
        self.assertEqual(run.call_args[1].get("creationflags"), 0x08000000)

    def test_bl243_t4_a_command_without_output_streams_still_runs(self):
        with mock.patch.dict(os.environ, {"PACKLEADER_NO_HOOK": "1", "PACKLEADER_NO_NAG": "1"}), \
                mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            code = cli.entry(["nag", "scan"])
            for stream in (sys.stdout, sys.stderr):
                stream.close()
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
