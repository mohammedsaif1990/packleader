"""Tests for BL-207: an upgrade that cannot leave the installed tool broken.

Patches and fakes in a temp dir: never the real uv, never the real tool folder.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from packleader import upgrade
from tests.test_upgrade_install import _run_cli

EXE = "python.exe" if os.name == "nt" else "python3.12"
HOLDER = "plbl207hold.exe"


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


class ToolPythonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pl-bl207-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "base")
        self.python = os.path.join(self.home, EXE)
        _write(self.python, "")
        self.own = os.path.join(self.tmp, "tools", "packleader")
        _write(os.path.join(self.own, "uv-receipt.toml"), "")
        self.cfg("packleader")

    def cfg(self, pkg):
        _write(os.path.join(self.tmp, "tools", pkg, "pyvenv.cfg"),
               "home = %s\nimplementation = CPython\nversion_info = 3.12.10\n" % self.home)

    def test_own_env(self):
        self.assertEqual(upgrade.tool_python("packleader", self.own), self.python)

    def test_sibling_env(self):
        self.cfg("radarhound")
        self.assertEqual(upgrade.tool_python("radarhound", self.own), self.python)

    def test_unknown(self):
        self.assertIsNone(upgrade.tool_python("radarhound", self.own))
        os.remove(self.python)
        self.assertIsNone(upgrade.tool_python("packleader", self.own))

    def test_not_a_uv_tool(self):
        os.remove(os.path.join(self.own, "uv-receipt.toml"))
        self.assertIsNone(upgrade.tool_python("packleader", self.own))


class AttemptsTest(unittest.TestCase):
    def test_argvs_keep_the_python_except_in_the_last(self):
        first, retry, plain = upgrade.install_argvs("uv", "packleader", "9.9.9", "py")
        self.assertEqual(
            first, ["uv", "tool", "install", "--refresh", "--python", "py", "packleader==9.9.9"])
        self.assertEqual(
            retry,
            ["uv", "tool", "install", "--no-cache", "--force", "--python", "py", "packleader==9.9.9"])
        self.assertEqual(plain, ["uv", "tool", "install", "--force", "packleader==9.9.9"])

    def test_foreground_ends_with_the_plain_force(self):
        bad = SimpleNamespace(returncode=1, stdout="", stderr="x\n")
        good = SimpleNamespace(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(upgrade, "_uv_run", side_effect=[bad, bad, good]) as run, \
                mock.patch.object(upgrade.time, "sleep"):
            rc, _tail = upgrade.install("uv", "packleader", "9.9.9", "py")
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_args_list[2][0][0],
                         upgrade.install_argvs("uv", "packleader", "9.9.9", "py")[2])

    def test_dry_run_passes_the_python(self):
        with mock.patch.object(upgrade, "tool_python", return_value="C:\\py\\python.exe"), \
                mock.patch.object(upgrade, "installed", return_value="0.0.1"), \
                mock.patch.object(upgrade, "busy", return_value=[]), \
                mock.patch.object(upgrade, "in_index", return_value=True), \
                mock.patch.dict(os.environ, {"PACKLEADER_UV": "fake-uv"}):
            rc, out, _err = _run_cli([
                "upgrade", "install", "--version", "9.9.9", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("--python", out)
        self.assertIn("C:\\py\\python.exe", out)

    def test_script_looks_before_every_uv_call(self):
        text = upgrade.handoff_script(
            "C:\\tools\\uv.exe", "packleader", "9.9.9", [111], "C:\\tmp\\up.log", python="C:\\py.exe")
        rows = text.split("\r\n")
        calls = [n for n, row in enumerate(rows) if row.startswith('call "')]
        self.assertEqual(len(calls), 5)
        looks = [n for n, row in enumerate(rows) if row == "call :plquiet"]
        # one look before the first install, the repair (whose install follows at once) and both retries
        self.assertEqual(len(looks), 4)
        self.assertIn('"--python" "C:\\py.exe"', rows[calls[0]])
        self.assertNotIn("--python", rows[calls[-1]])
        for exe in upgrade.HANDOFF_EXES:
            self.assertIn('"IMAGENAME eq %s"' % exe, text)


@unittest.skipUnless(os.name == "nt", "needs Windows cmd")
class QuietWaitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pl-bl207-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.holder = os.path.join(self.tmp, HOLDER)
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "PING.EXE"), self.holder)
        self.record = os.path.join(self.tmp, "record.txt")
        self.fake = os.path.join(self.tmp, "fakeuv.cmd")
        _write(self.fake, '@echo off\r\necho %%*>> "%s"\r\nexit /b 0\r\n' % self.record)

    def hold(self, pings):
        child = subprocess.Popen(
            [self.holder, "-n", str(pings), "127.0.0.1"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop():
            child.kill()
            child.wait(timeout=30)
        self.addCleanup(stop)
        return child

    def run_script(self, quiet_polls):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait(timeout=30)
        log = os.path.join(self.tmp, "up.log")
        bat = os.path.join(self.tmp, "hand.cmd")
        _write(bat, upgrade.handoff_script(
            self.fake, "packleader", "9.9.9", [dead.pid], log, retry_wait=0,
            exes=(HOLDER,), quiet_polls=quiet_polls))
        done = subprocess.run(["cmd", "/v:off", "/c", bat], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0)
        with open(log, encoding="utf-8", errors="replace") as handle:
            return [line.strip() for line in handle.read().splitlines() if line.strip()]

    def test_installs_nothing_while_it_runs(self):
        self.hold(60)
        lines = self.run_script(quiet_polls=1)
        self.assertFalse(os.path.exists(self.record))
        self.assertIn("nothing installed", lines[0])
        self.assertEqual(lines[-1], "exit=1")
        self.assertEqual(
            [line for line in lines if line.startswith("recover:")], ["recover: pl upgrade install"])

    def test_waits_until_it_ends(self):
        child = self.hold(4)
        lines = self.run_script(quiet_polls=60)
        self.assertIsNotNone(child.poll())
        self.assertTrue(os.path.exists(self.record))
        self.assertEqual(lines[-1], "exit=0")


if __name__ == "__main__":
    unittest.main()
