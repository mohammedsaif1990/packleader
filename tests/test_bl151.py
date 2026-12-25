"""Tests for BL-151 round 3: one --no-cache retry and failed hand-off report."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from packleader import cli, upgrade


def _run_cli(argv):
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf):
        with contextlib.redirect_stderr(err):
            rc = cli.main(argv)
    return (rc, buf.getvalue(), err.getvalue())


class Bl151Test(unittest.TestCase):
    def test_t1_retry_after_failed_install(self):
        first = SimpleNamespace(
            returncode=1, stdout="",
            stderr="no version of radarhound==9.9.9\n")
        second = SimpleNamespace(
            returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(
            upgrade.subprocess, "run",
            side_effect=[first, second],
        ) as run, mock.patch.object(
            upgrade.time, "sleep",
        ) as sleep:
            rc, tail = upgrade.install("fake-uv", "radarhound", "9.9.9")
        self.assertEqual(upgrade.RETRY_WAIT_S, 30)
        self.assertEqual(rc, 0)
        self.assertEqual(tail, ["ok"])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[1][0][0],
            ["fake-uv", "tool", "install", "--no-cache", "--force",
             "radarhound==9.9.9"],
        )
        self.assertEqual(sleep.call_count, 1)
        sleep.assert_called_once_with(upgrade.RETRY_WAIT_S)

    def test_t2_first_install_ok_no_wait(self):
        ok = SimpleNamespace(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(
            upgrade.subprocess, "run", return_value=ok,
        ) as run, mock.patch.object(
            upgrade.time, "sleep",
        ) as sleep:
            rc, tail = upgrade.install("fake-uv", "radarhound", "9.9.9")
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "needs Windows cmd")
    def test_t3_handoff_retries_with_no_cache(self):
        tmp = tempfile.mkdtemp(prefix="pl-test-bl151-")
        try:
            record = os.path.join(tmp, "record.txt")
            seen = os.path.join(tmp, "seen.txt")
            fake = os.path.join(tmp, "fakeuv.cmd")
            with open(fake, "w", encoding="utf-8", newline="") as handle:
                handle.write("@echo off\r\n")
                handle.write('echo %%*>> "%s"\r\n' % record)
                handle.write('if exist "%s" exit /b 0\r\n' % seen)
                handle.write('echo seen> "%s"\r\n' % seen)
                handle.write("exit /b 1\r\n")
            log = os.path.join(tmp, "up.log")
            probe = subprocess.Popen([sys.executable, "-c", "pass"])
            probe.wait(timeout=30)
            script = upgrade.handoff_script(
                fake, "packleader", "9.9.9", [probe.pid], log,
                retry_wait=0, exes=())
            bat = os.path.join(tmp, "hand.cmd")
            with open(bat, "w", encoding="utf-8", newline="") as handle:
                handle.write(script)
            done = subprocess.run(
                ["cmd", "/v:off", "/c", bat],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(done.returncode, 0)
            with open(record, encoding="utf-8") as handle:
                rows = [
                    line.replace('"', "").strip()
                    for line in handle.read().splitlines()
                    if line.strip()
                ]
            self.assertEqual(rows, [
                "tool install --refresh packleader==9.9.9",
                "tool install --no-cache --force packleader==9.9.9",
            ])
            with open(log, encoding="utf-8") as handle:
                log_lines = handle.read().splitlines()
            self.assertTrue(
                any(
                    line.strip().startswith(
                        "retry: install failed, waiting 0 s")
                    for line in log_lines
                )
            )
            non_empty = [line for line in log_lines if line.strip()]
            self.assertTrue(non_empty)
            self.assertEqual(non_empty[-1], "exit=0")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_t4_last_handoff(self):
        tmp = tempfile.mkdtemp(prefix="pl-test-bl151-")
        try:
            with mock.patch.object(
                upgrade.tempfile, "gettempdir", return_value=tmp,
            ):
                self.assertIsNone(upgrade.last_handoff())
                first = os.path.join(
                    tmp, "packleader-upgrade-20261219-100000.log")
                second = os.path.join(
                    tmp, "packleader-upgrade-20261219-110000.log")
                with open(first, "w", encoding="utf-8", newline="") as handle:
                    handle.write("x\nexit=0\n")
                with open(second, "w", encoding="utf-8", newline="") as handle:
                    handle.write("boom\nexit=1\n")
                self.assertEqual(
                    upgrade.last_handoff(), (second, 1))
                third = os.path.join(
                    tmp, "packleader-upgrade-20261219-120000.log")
                with open(third, "w", encoding="utf-8", newline="") as handle:
                    handle.write("still running\n")
                self.assertEqual(
                    upgrade.last_handoff(), (third, None))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_t5_check_reports_failed_handoff(self):
        tmp = tempfile.mkdtemp(prefix="pl-test-bl151-")
        try:
            name = os.path.join(
                tmp, "packleader-upgrade-20261219-110000.log")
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
                rc, out, err = _run_cli(["upgrade", "check"])
            self.assertEqual(rc, 0)
            self.assertIn(
                "last install: failed (exit 2), log %s" % name, out)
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
                rc2, out2, err2 = _run_cli(
                    ["upgrade", "check", "--tool", "radarhound"])
            for line in out2.splitlines():
                self.assertFalse(line.startswith("last install:"))
            with open(name, "w", encoding="utf-8", newline="") as handle:
                handle.write("boom\nexit=0\n")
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
                self.assertFalse(line.startswith("last install:"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
