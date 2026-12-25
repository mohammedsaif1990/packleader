"""Tests for pl upgrade install (BL-30c-2, round 1).

Patches only and fakes in a temp dir: never the real uv, never the real
tool installs. New temp files live in the system temp dir only.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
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


def _handoff_files():
    try:
        names = os.listdir(tempfile.gettempdir())
    except OSError:
        return set()
    return set(name for name in names if name.startswith("packleader-upgrade-"))


class UpgradeInstallTest(unittest.TestCase):
    def test_bl30c2_t1_already_at_target(self):
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="1.2.3"
        ), mock.patch.object(
            upgrade.subprocess, "run"
        ) as run, mock.patch.object(
            upgrade.subprocess, "Popen"
        ) as popen:
            rc, out, err = _run_cli(["upgrade", "install"])
        self.assertEqual(rc, 0)
        self.assertIn("already at 1.2.3", out)
        run.assert_not_called()
        popen.assert_not_called()

    def test_bl30c2_t2_wait_zero_gate(self):
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy",
            return_value=["10 python -m packleader wait j"],
        ), mock.patch.object(
            upgrade.subprocess, "run"
        ) as run, mock.patch.object(
            upgrade.subprocess, "Popen"
        ) as popen:
            rc, out, err = _run_cli(["upgrade", "install", "--wait", "0"])
        self.assertEqual(rc, 3)
        self.assertIn("busy:", out)
        self.assertIn("10 python -m packleader wait j", out)
        run.assert_not_called()
        popen.assert_not_called()

        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy", return_value=[]
        ), mock.patch.object(
            upgrade, "in_index", return_value=False
        ), mock.patch.object(
            upgrade.subprocess, "run"
        ) as run2, mock.patch.object(
            upgrade.subprocess, "Popen"
        ) as popen2:
            rc, out, err = _run_cli(["upgrade", "install"])
        self.assertEqual(rc, 4)
        self.assertIn("index: 1.2.3 not in the PyPI index yet", out)
        run2.assert_not_called()
        popen2.assert_not_called()

    def test_bl30c2_t3_wait_then_go(self):
        busy_seq = [["7 pl.exe wait j"], ["7 pl.exe wait j"], []]
        good = SimpleNamespace(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy", side_effect=busy_seq
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ), mock.patch.object(
            time, "monotonic", return_value=1000.0
        ), mock.patch.object(
            time, "sleep"
        ) as sleep, mock.patch.object(
            upgrade.subprocess, "run", return_value=good
        ) as run, mock.patch.dict(
            os.environ, {"PACKLEADER_UV": "fake-uv"}
        ):
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound", "--wait", "5",
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(out.count("waiting: busy"), 1)
        self.assertIn("installed: radarhound==1.2.3", out)
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(run.called)

    def test_bl30c2_t3_wait_deadline_busy(self):
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy", return_value=["7 pl.exe wait j"]
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ), mock.patch.object(
            time, "monotonic", side_effect=[0.0, 100.0, 400.0]
        ), mock.patch.object(
            time, "sleep"
        ) as sleep, mock.patch.object(
            upgrade.subprocess, "run"
        ) as run, mock.patch.object(
            upgrade.subprocess, "Popen"
        ) as popen, mock.patch.dict(
            os.environ, {"PACKLEADER_UV": "fake-uv"}
        ):
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound", "--wait", "5",
            ])
        self.assertEqual(rc, 3)
        self.assertIn("waiting: busy", out)
        self.assertTrue(sleep.called)
        run.assert_not_called()
        popen.assert_not_called()

    def test_bl30c2_t4_foreground_install(self):
        install_argv = [
            "fake-uv", "tool", "install", "--refresh",
            "radarhound==9.9.9",
        ]
        repair_argv = ["fake-uv", "tool", "uninstall", "radarhound"]

        def base_patches():
            return (
                mock.patch.object(
                    upgrade, "installed", return_value="0.0.1"),
                mock.patch.object(upgrade, "busy", return_value=[]),
                mock.patch.object(upgrade, "in_index", return_value=True),
                mock.patch.dict(os.environ, {"PACKLEADER_UV": "fake-uv"}),
            )

        lines = ["line%02d" % i for i in range(25)]
        ok = SimpleNamespace(
            returncode=0, stdout="\n".join(lines) + "\n\n", stderr="")
        with contextlib.ExitStack() as stack:
            for entered in base_patches():
                stack.enter_context(entered)
            run = stack.enter_context(mock.patch.object(
                upgrade.subprocess, "run", return_value=ok))
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound",
                "--version", "9.9.9",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("installed: radarhound==9.9.9", out)
        self.assertNotIn("line04", out)
        self.assertIn("line05", out)
        self.assertIn("line24", out)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args[0][0], install_argv)
        kwargs = run.call_args[1]
        self.assertTrue(kwargs.get("capture_output"))
        self.assertTrue(kwargs.get("text"))
        self.assertEqual(kwargs.get("encoding"), "utf-8")
        self.assertEqual(kwargs.get("errors"), "replace")

        bad = SimpleNamespace(returncode=1, stdout="boom\n", stderr="nope\n")
        with contextlib.ExitStack() as stack:
            for entered in base_patches():
                stack.enter_context(entered)
            run = stack.enter_context(mock.patch.object(
                upgrade.subprocess, "run", return_value=bad))
            sleep = stack.enter_context(mock.patch.object(
                upgrade.time, "sleep"))
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound",
                "--version", "9.9.9",
            ])
        self.assertEqual(rc, 5)
        self.assertIn("packleader: error: install failed (exit 1)", err)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args_list[0][0][0], install_argv)
        self.assertEqual(
            run.call_args_list[1][0][0],
            ["fake-uv", "tool", "install", "--no-cache", "--force",
             "radarhound==9.9.9"],
        )
        self.assertEqual(
            run.call_args_list[2][0][0],
            ["fake-uv", "tool", "install", "--force", "radarhound==9.9.9"],
        )
        self.assertEqual(sleep.call_count, 1)
        sleep.assert_called_once_with(30)

        first = SimpleNamespace(
            returncode=1, stdout="x\n", stderr="No pyvenv.cfg\n")
        repaired = SimpleNamespace(returncode=0, stdout="", stderr="")
        third = SimpleNamespace(returncode=0, stdout="fresh\n", stderr="")
        with contextlib.ExitStack() as stack:
            for entered in base_patches():
                stack.enter_context(entered)
            run = stack.enter_context(mock.patch.object(
                upgrade.subprocess, "run",
                side_effect=[first, repaired, third]))
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound",
                "--version", "9.9.9",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("installed: radarhound==9.9.9", out)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args_list[0][0][0], install_argv)
        self.assertEqual(run.call_args_list[1][0][0], repair_argv)
        self.assertEqual(run.call_args_list[2][0][0], install_argv)

    def test_bl30c2_t5_no_uv(self):
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy", return_value=[]
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ), mock.patch(
            "shutil.which", return_value=None
        ):
            with mock.patch.dict(os.environ):
                os.environ.pop("PACKLEADER_UV", None)
                rc, out, err = _run_cli(
                    ["upgrade", "install", "--tool", "radarhound"])
        self.assertEqual(rc, 2)
        self.assertIn("uv not found", err)

        with mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ):
            rc, out, err = _run_cli(
                ["upgrade", "install", "--wait", "-1"])
        self.assertEqual(rc, 2)
        self.assertIn("packleader: error: --wait must be >= 0", err)

    def test_bl30c2_t6_dry_run_foreground(self):
        before = _handoff_files()
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy", return_value=[]
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ), mock.patch.object(
            upgrade.subprocess, "run"
        ) as run, mock.patch.object(
            upgrade.subprocess, "Popen"
        ) as popen, mock.patch.dict(
            os.environ, {"PACKLEADER_UV": "fake-uv"}
        ):
            rc, out, err = _run_cli([
                "upgrade", "install", "--tool", "radarhound", "--dry-run",
            ])
        self.assertEqual(rc, 0)
        self.assertIn(
            "would run: fake-uv tool install --refresh radarhound==1.2.3",
            out,
        )
        run.assert_not_called()
        popen.assert_not_called()
        self.assertEqual(_handoff_files(), before)

    def test_bl30c2_t6_dry_run_handoff(self):
        before = _handoff_files()
        with mock.patch.object(
            upgrade, "latest", return_value="1.2.3"
        ), mock.patch.object(
            upgrade, "installed", return_value="0.0.1"
        ), mock.patch.object(
            upgrade, "busy", return_value=[]
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ), mock.patch.object(
            os, "name", "nt"
        ), mock.patch.object(
            upgrade.subprocess, "run"
        ) as run, mock.patch.object(
            upgrade.subprocess, "Popen"
        ) as popen, mock.patch.dict(
            os.environ, {"PACKLEADER_UV": "fake-uv"}
        ):
            rc, out, err = _run_cli(["upgrade", "install", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("would hand off: ", out)
        self.assertIn(".cmd", out)
        self.assertIn("tasklist", out)
        self.assertIn("No pyvenv.cfg", out)
        run.assert_not_called()
        popen.assert_not_called()
        self.assertEqual(_handoff_files(), before)

    def test_bl30c2_t7_handoff_script_text(self):
        text = upgrade.handoff_script(
            "C:\\tools\\uv.exe", "packleader", "9.9.9",
            [111, 222], "C:\\tmp\\up.log",
        )
        self.assertIn("\r\n", text)
        self.assertNotIn("\n", text.replace("\r\n", ""))
        self.assertIn('"%SystemRoot%\\System32\\tasklist.exe"', text)
        self.assertIn('"%SystemRoot%\\System32\\find.exe"', text)
        self.assertIn('"%SystemRoot%\\System32\\findstr.exe"', text)
        self.assertIn('"%SystemRoot%\\System32\\PING.EXE"', text)
        self.assertIn(
            '"%SystemRoot%\\System32\\tasklist.exe" /fi "PID eq 111" '
            '/nh | "%SystemRoot%\\System32\\find.exe" " 111 " >nul',
            text)
        self.assertIn(
            '"%SystemRoot%\\System32\\tasklist.exe" /fi "PID eq 222" '
            '/nh | "%SystemRoot%\\System32\\find.exe" " 222 " >nul',
            text)
        self.assertIn(
            '"%SystemRoot%\\System32\\PING.EXE" -n 2 127.0.0.1 >nul',
            text)
        self.assertIn(
            '"C:\\tools\\uv.exe" "tool" "install" "--refresh" '
            '"packleader==9.9.9"',
            text,
        )
        self.assertIn(
            '"C:\\tools\\uv.exe" "tool" "uninstall" "packleader"', text)
        self.assertIn(
            '"%SystemRoot%\\System32\\findstr.exe" '
            '/c:"No pyvenv.cfg" "C:\\tmp\\up.log" >nul',
            text)
        self.assertIn("exit=", text)
        self.assertIn("if %PLW% GEQ 120 goto pldone_111", text)
        self.assertIn("if %PLW% GEQ 120 goto pldone_222", text)
        self.assertIn("set PLRC=%errorlevel%", text)
        self.assertIn('>> "C:\\tmp\\up.log" echo exit=%PLRC%', text)
        self.assertNotIn("echo exit=%PLRC%>>", text)
        self.assertIn(
            '"C:\\tools\\uv.exe" "tool" "install" "--no-cache" "--force" '
            '"packleader==9.9.9"',
            text,
        )
        self.assertIn(
            '"%SystemRoot%\\System32\\PING.EXE" -n 31 127.0.0.1 >nul',
            text)
        self.assertIn("if errorlevel 1 goto plretry", text)
        uv_lines = [
            line for line in text.splitlines()
            if '"C:\\tools\\uv.exe"' in line
        ]
        self.assertEqual(len(uv_lines), 5)
        for line in uv_lines:
            self.assertTrue(line.startswith('call "'), line)
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.handoff_script(
                "C:\\a%b\\uv.exe", "packleader", "9.9.9",
                [111], "C:\\tmp\\up.log",
            )

    @unittest.skipUnless(os.name == "nt", "needs Windows cmd")
    def test_bl30c2_t8_handoff_runs_under_cmd(self):
        import shutil as _shutil
        tmp = tempfile.mkdtemp(prefix="pl-up-")
        try:
            shim = os.path.join(tmp, "shim")
            os.mkdir(shim)
            with open(
                os.path.join(shim, "find.cmd"),
                "w", encoding="utf-8", newline="",
            ) as handle:
                handle.write("@echo off\r\n")
                handle.write("exit /b 1\r\n")
            env = dict(os.environ)
            env["PATH"] = shim + os.pathsep + env.get("PATH", "")
            record = os.path.join(tmp, "record.txt")
            log = os.path.join(tmp, "up.log")
            fake = os.path.join(tmp, "fakeuv.cmd")
            with open(fake, "w", encoding="utf-8", newline="") as handle:
                handle.write("@echo off\r\n")
                handle.write('echo %%*>> "%s"\r\n' % record)
                handle.write("exit /b 0\r\n")
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(3)"])
            try:
                self.assertIsNone(child.poll())
                script = upgrade.handoff_script(
                    fake, "packleader", "9.9.9", [child.pid], log, exes=())
                bat = os.path.join(tmp, "hand.cmd")
                with open(bat, "w", encoding="utf-8", newline="") as handle:
                    handle.write(script)
                start = time.monotonic()
                done = subprocess.run(
                    ["cmd", "/v:off", "/c", bat],
                    capture_output=True, text=True, timeout=120,
                    env=env,
                )
                elapsed = time.monotonic() - start
            finally:
                try:
                    child.wait(timeout=30)
                except Exception:
                    child.kill()
            self.assertEqual(done.returncode, 0)
            self.assertGreaterEqual(elapsed, 2)
            self.assertIsNotNone(child.poll())
            with open(record, encoding="utf-8") as handle:
                got = handle.read().replace('"', "")
            self.assertIn("tool install --refresh packleader==9.9.9", got)
            with open(log, encoding="utf-8") as handle:
                log_lines = [
                    line for line in handle.read().splitlines()
                    if line.strip()
                ]
            self.assertTrue(log_lines)
            self.assertEqual(log_lines[-1], "exit=0")

            record2 = os.path.join(tmp, "record2.txt")
            seen = os.path.join(tmp, "seen.txt")
            fake2 = os.path.join(tmp, "fakeuv2.cmd")
            with open(fake2, "w", encoding="utf-8", newline="") as handle:
                handle.write("@echo off\r\n")
                handle.write('echo %%*>> "%s"\r\n' % record2)
                handle.write('if exist "%s" exit /b 0\r\n' % seen)
                handle.write('echo seen> "%s"\r\n' % seen)
                handle.write("echo No pyvenv.cfg\r\n")
                handle.write("exit /b 1\r\n")
            log2 = os.path.join(tmp, "up2.log")
            probe = subprocess.Popen([sys.executable, "-c", "pass"])
            probe.wait(timeout=30)
            script2 = upgrade.handoff_script(
                fake2, "packleader", "9.9.9", [probe.pid], log2, exes=())
            bat2 = os.path.join(tmp, "hand2.cmd")
            with open(bat2, "w", encoding="utf-8", newline="") as handle:
                handle.write(script2)
            done2 = subprocess.run(
                ["cmd", "/v:off", "/c", bat2],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(done2.returncode, 0)
            with open(record2, encoding="utf-8") as handle:
                rows = [
                    line.replace('"', "").strip()
                    for line in handle.read().splitlines()
                    if line.strip()
                ]
            self.assertEqual(rows, [
                "tool install --refresh packleader==9.9.9",
                "tool uninstall packleader",
                "tool install --refresh packleader==9.9.9",
            ])
            with open(log2, encoding="utf-8") as handle:
                log2_lines = [
                    line for line in handle.read().splitlines()
                    if line.strip()
                ]
            self.assertTrue(log2_lines)
            self.assertEqual(log2_lines[-1], "exit=0")

            record3 = os.path.join(tmp, "record3.txt")
            fake3 = os.path.join(tmp, "fakeuv3.cmd")
            with open(fake3, "w", encoding="utf-8", newline="") as handle:
                handle.write("@echo off\r\n")
                handle.write('echo %%*>> "%s"\r\n' % record3)
                handle.write("exit /b 3\r\n")
            log3 = os.path.join(tmp, "up3.log")
            probe3 = subprocess.Popen([sys.executable, "-c", "pass"])
            probe3.wait(timeout=30)
            script3 = upgrade.handoff_script(
                fake3, "packleader", "9.9.9", [probe3.pid], log3,
                retry_wait=0, exes=())
            bat3 = os.path.join(tmp, "hand3.cmd")
            with open(bat3, "w", encoding="utf-8", newline="") as handle:
                handle.write(script3)
            done3 = subprocess.run(
                ["cmd", "/v:off", "/c", bat3],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(done3.returncode, 0)
            with open(record3, encoding="utf-8") as handle:
                rows3 = [
                    line.replace('"', "").strip()
                    for line in handle.read().splitlines()
                    if line.strip()
                ]
            self.assertEqual(rows3, [
                "tool install --refresh packleader==9.9.9",
                "tool install --no-cache --force packleader==9.9.9",
                "tool install --force packleader==9.9.9",
            ])
            with open(log3, encoding="utf-8") as handle:
                log3_lines = [
                    line for line in handle.read().splitlines()
                    if line.strip()
                ]
            self.assertTrue(log3_lines)
            self.assertEqual(log3_lines[-1], "exit=3")
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)

    def test_bl30c2_t9_start_handoff(self):
        import shutil as _shutil
        tmp = tempfile.mkdtemp(prefix="pl-up-")
        try:
            path = os.path.join(tmp, "packleader-upgrade-x.cmd")
            flags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(
                    subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
            )
            with mock.patch.object(
                upgrade.subprocess, "Popen"
            ) as popen:
                upgrade.start_handoff("echo hi\r\n", path)
            with open(path, encoding="utf-8", newline="") as handle:
                self.assertEqual(handle.read(), "echo hi\r\n")
            self.assertEqual(popen.call_count, 1)
            argv = popen.call_args[0][0]
            kwargs = popen.call_args[1]
            self.assertEqual(argv, ["cmd", "/v:off", "/c", path])
            self.assertIs(kwargs.get("stdin"), subprocess.DEVNULL)
            self.assertIs(kwargs.get("stdout"), subprocess.DEVNULL)
            self.assertIs(kwargs.get("stderr"), subprocess.DEVNULL)
            self.assertEqual(kwargs.get("creationflags"), flags)
            os.remove(path)
            proc = mock.Mock()
            with mock.patch.object(
                upgrade.subprocess, "Popen"
            ) as popen2:
                popen2.side_effect = [OSError("no job"), proc]
                got = upgrade.start_handoff("echo hi\r\n", path)
            self.assertTrue(os.path.exists(path))
            self.assertIs(got, proc)
            self.assertEqual(popen2.call_count, 2)
            second = popen2.call_args[1].get("creationflags")
            self.assertEqual(
                second,
                flags & ~getattr(
                    subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0),
            )
            os.remove(path)
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
