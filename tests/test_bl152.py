"""Tests for BL-152: --force retry and the recover command."""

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
from tests.test_bl151 import _run_cli


class Bl152Test(unittest.TestCase):
    def test_t1_retry_uses_no_cache_force(self):
        first = SimpleNamespace(
            returncode=1, stdout="",
            stderr="no version of radarhound==9.9.9\n")
        second = SimpleNamespace(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(
            upgrade, "_uv_run", side_effect=[first, second],
        ) as run, mock.patch.object(
            upgrade.time, "sleep",
        ) as sleep:
            rc, tail = upgrade.install("fake-uv", "radarhound", "9.9.9")
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[1][0][0],
            ["fake-uv", "tool", "install", "--no-cache", "--force",
             "radarhound==9.9.9"],
        )
        self.assertEqual(sleep.call_count, 1)
        sleep.assert_called_once_with(upgrade.RETRY_WAIT_S)

    def test_t2_handoff_text_and_recover_command(self):
        text = upgrade.handoff_script(
            "C:\\tools\\uv.exe", "packleader", "9.9.9",
            [111], "C:\\tmp\\up.log",
        )
        self.assertIn(
            '"--no-cache" "--force" "packleader==9.9.9"', text)
        self.assertIn("once more with --no-cache --force", text)
        want = (
            'if %PLRC% NEQ 0 >> "C:\\tmp\\up.log" '
            "echo recover: uv tool install --force packleader==9.9.9"
        )
        self.assertIn(want, text)
        rows = text.splitlines()
        self.assertLess(
            rows.index(":plinstalled"), rows.index(want))
        self.assertLess(
            rows.index(want),
            rows.index('>> "C:\\tmp\\up.log" echo exit=%PLRC%'),
        )
        self.assertEqual(
            upgrade.recover_command("packleader", "9.9.9"),
            "uv tool install --force packleader==9.9.9",
        )
        for bad in ("1&calc", "1|x", "1>x", "1^x", "1(x"):
            with self.assertRaises(upgrade.UpgradeError):
                upgrade.handoff_script(
                    "C:\\tools\\uv.exe", "packleader", bad,
                    [111], "C:\\tmp\\up.log",
                )

    @unittest.skipUnless(os.name == "nt", "needs Windows cmd")
    def test_t3_handoff_log_recover_line(self):
        tmp = tempfile.mkdtemp(prefix="pl-test-bl152-")
        try:
            fail = os.path.join(tmp, "failuv.cmd")
            with open(fail, "w", encoding="utf-8", newline="") as handle:
                handle.write("@echo off\r\n")
                handle.write("exit /b 1\r\n")
            log = os.path.join(tmp, "up.log")
            probe = subprocess.Popen([sys.executable, "-c", "pass"])
            probe.wait(timeout=30)
            script = upgrade.handoff_script(
                fail, "packleader", "9.9.9", [probe.pid], log,
                retry_wait=0, exes=())
            bat = os.path.join(tmp, "hand.cmd")
            with open(bat, "w", encoding="utf-8", newline="") as handle:
                handle.write(script)
            done = subprocess.run(
                ["cmd", "/v:off", "/c", bat],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(done.returncode, 0)
            with open(log, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
            non_empty = [line for line in lines if line.strip()]
            self.assertTrue(non_empty)
            self.assertEqual(non_empty[-1], "exit=1")
            self.assertIn(
                "recover: uv tool install --force packleader==9.9.9",
                lines,
            )
            self.assertLess(
                lines.index(
                    "recover: uv tool install --force packleader==9.9.9"),
                lines.index("exit=1"),
            )

            ok = os.path.join(tmp, "okuv.cmd")
            with open(ok, "w", encoding="utf-8", newline="") as handle:
                handle.write("@echo off\r\n")
                handle.write("exit /b 0\r\n")
            log2 = os.path.join(tmp, "up2.log")
            probe2 = subprocess.Popen([sys.executable, "-c", "pass"])
            probe2.wait(timeout=30)
            script2 = upgrade.handoff_script(
                ok, "packleader", "9.9.9", [probe2.pid], log2,
                retry_wait=0, exes=())
            bat2 = os.path.join(tmp, "hand2.cmd")
            with open(bat2, "w", encoding="utf-8", newline="") as handle:
                handle.write(script2)
            done2 = subprocess.run(
                ["cmd", "/v:off", "/c", bat2],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(done2.returncode, 0)
            with open(log2, encoding="utf-8") as handle:
                lines2 = handle.read().splitlines()
            self.assertFalse(
                [line for line in lines2 if line.startswith("recover:")])
            non_empty2 = [line for line in lines2 if line.strip()]
            self.assertTrue(non_empty2)
            self.assertEqual(non_empty2[-1], "exit=0")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_t4_check_prints_recover(self):
        tmp = tempfile.mkdtemp(prefix="pl-test-bl152-")
        try:
            name = os.path.join(
                tmp, "packleader-upgrade-20261219-110000.log")
            with open(name, "w", encoding="utf-8", newline="") as handle:
                handle.write(
                    "boom\n"
                    "recover: uv tool install --force packleader==9.9.9\n"
                    "exit=2\n")
            with mock.patch.object(
                upgrade.tempfile, "gettempdir", return_value=tmp,
            ), mock.patch.object(
                upgrade, "latest", return_value="9.9.9",
            ), mock.patch.object(
                upgrade, "installed", return_value="9.9.8",
            ), mock.patch.object(
                upgrade, "busy", return_value=[],
            ), mock.patch.object(
                upgrade, "in_index", return_value=True,
            ):
                rc, out, err = _run_cli(["upgrade", "check"])
            self.assertEqual(rc, 0)
            self.assertIn(
                "last install: failed (exit 2), log %s" % name, out)
            self.assertIn(
                "recover: uv tool install --force packleader==9.9.9",
                out,
            )
            with open(name, "w", encoding="utf-8", newline="") as handle:
                handle.write("boom\nexit=2\n")
            with mock.patch.object(
                upgrade.tempfile, "gettempdir", return_value=tmp,
            ), mock.patch.object(
                upgrade, "latest", return_value="9.9.9",
            ), mock.patch.object(
                upgrade, "installed", return_value="9.9.8",
            ), mock.patch.object(
                upgrade, "busy", return_value=[],
            ), mock.patch.object(
                upgrade, "in_index", return_value=True,
            ):
                rc2, out2, err2 = _run_cli(["upgrade", "check"])
            self.assertEqual(rc2, 0)
            self.assertIn(
                "last install: failed (exit 2), log %s" % name, out2)
            self.assertIn(
                "recover: uv tool install --force packleader", out2)
            with open(name, "w", encoding="utf-8", newline="") as handle:
                handle.write("ok\nexit=0\n")
            with mock.patch.object(
                upgrade.tempfile, "gettempdir", return_value=tmp,
            ), mock.patch.object(
                upgrade, "latest", return_value="9.9.9",
            ), mock.patch.object(
                upgrade, "installed", return_value="9.9.8",
            ), mock.patch.object(
                upgrade, "busy", return_value=[],
            ), mock.patch.object(
                upgrade, "in_index", return_value=True,
            ):
                rc3, out3, err3 = _run_cli(["upgrade", "check"])
            for line in out3.splitlines():
                self.assertFalse(line.startswith("recover:"))
            self.assertIsNone(
                upgrade.handoff_recover(os.path.join(tmp, "missing.log")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_t5_foreground_failure_names_recover(self):
        with mock.patch.object(
            upgrade, "install", return_value=(1, ["x"]),
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1",
        ), mock.patch.object(
            upgrade, "busy", return_value=[],
        ), mock.patch.object(
            upgrade, "in_index", return_value=True,
        ), mock.patch.dict(
            os.environ, {"PACKLEADER_UV": "fake-uv"},
        ):
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound",
                "--version", "9.9.9",
            ])
        self.assertEqual(rc, 5)
        self.assertIn(
            "packleader: recover: "
            "uv tool install --force radarhound==9.9.9", err)


if __name__ == "__main__":
    unittest.main()
