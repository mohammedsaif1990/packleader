"""BL-249: text read from a Windows host keeps its letters, whatever the code page of the host's console is."""

import ctypes
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import remote_git
from packleader.product import Host
from tests.support import temp_dir

TEXT = "a \u00b7 \u0645\u0631\u062d\u0628\u0627"
FAKE_SSH = str(Path(__file__).with_name("fake_ssh.py"))
HOST = Host("box", "fakehost", "windows", "powershell", "C:/work", ())


class HostTextTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "needs Windows PowerShell")
    def test_bl249_t1_a_file_and_git_output_keep_their_letters(self):
        console = ctypes.windll.kernel32
        self.addCleanup(console.SetConsoleOutputCP, console.GetConsoleOutputCP())
        console.SetConsoleOutputCP(437)
        with temp_dir(prefix="pl-test-bl249-") as tmp:
            path = Path(tmp) / "brief.md"
            path.write_bytes((TEXT + "\n").encode("utf-8"))
            for args in (["init", "-q"], ["add", "."]):
                subprocess.run(["git", "-C", tmp] + args, check=True, capture_output=True)
            ssh = json.dumps([sys.executable, FAKE_SSH, "ssh"])
            with mock.patch.dict(os.environ, {"PACKLEADER_SSH": ssh}):
                self.assertEqual((remote_git.cat(HOST, path) or "").strip(), TEXT)
                self.assertEqual(remote_git.run_git(HOST, tmp, "show", ":brief.md")[0], TEXT)

    def test_bl249_t2_the_encoding_is_set_before_anything_is_written(self):
        with mock.patch("packleader.remote_win.run_ps", return_value="x\n__PL_RC=0") as run:
            self.assertEqual(remote_git.cat(HOST, "C:/work/a.md"), "x")
            self.assertEqual(remote_git.run_git(HOST, "C:/work", "status")[0], "x")
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertTrue(call[0][1].startswith("try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 }"), call)


if __name__ == "__main__":
    unittest.main()
