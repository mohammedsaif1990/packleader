"""Tests for BL-150: upgrade check sees every running pl (round 1)."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from packleader import upgrade


def _nt_lines(rows):
    return "\n".join("%d\t%d\t%s" % (pid, ppid, cmd) for pid, ppid, cmd in rows)


def _posix_lines(rows):
    return "\n".join("  %d %d %s" % (pid, ppid, cmd) for pid, ppid, cmd in rows)


def _run_busy(osname, rows, own):
    if osname == "nt":
        stdout = _nt_lines(rows)
    else:
        stdout = _posix_lines(rows)
    with mock.patch.object(
        upgrade.os, "name", osname
    ), mock.patch.object(
        upgrade.shutil, "which", return_value=None
    ), mock.patch.object(
        upgrade.subprocess, "run",
        return_value=SimpleNamespace(returncode=0, stdout=stdout, stderr=""),
    ):
        return upgrade.busy(own)


class Bl150Test(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(upgrade, "RECHECK_S", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_t1_every_pl_counts(self):
        rows = [
            (20, 5, "pl round audit/01 -m x"),
            (21, 5, '"C:\\Program Files\\u\\bin\\pl.exe" gate audit/01'),
            (22, 5, "/home/u/.local/bin/pl nag"),
            (23, 5, "C:\\Users\\u\\AppData\\Roaming\\uv\\tools\\packleader\\Scripts\\python.exe x.py"),
            (24, 5, "python -m packleader round audit/01"),
            (25, 5, "packleader.exe health"),
            (26, 5, "PL.EXE verify audit/01"),
            (27, 5, "plink.exe -ssh host"),
            (28, 5, "notepad apple.txt"),
            (29, 5, 'git commit -m "fix pl round"'),
            (30, 5, 'bash -c "ls"'),
        ]
        for osname in ("nt", "posix"):
            with self.subTest(osname=osname):
                got = _run_busy(osname, rows, {99})
                pids = [int(line.split(None, 1)[0]) for line in got]
                self.assertEqual(pids, [20, 21, 22, 23, 24, 25, 26])

    def test_t2_parents_excluded(self):
        rows = [
            (30, 1, '"C:\\u\\.local\\bin\\pl.exe" upgrade check'),
            (31, 30, "C:\\u\\uv\\tools\\packleader\\Scripts\\python.exe C:\\u\\.local\\bin\\pl.exe upgrade check"),
            (32, 31, "C:\\Python313\\python.exe C:\\u\\.local\\bin\\pl.exe upgrade check"),
            (40, 5, "pl round audit/02 -m y"),
        ]
        for osname in ("nt", "posix"):
            with self.subTest(osname=osname):
                got = _run_busy(osname, rows, {32, 31})
                self.assertEqual(got, ["40 pl round audit/02 -m y"])

    def test_t3_lister_argv(self):
        for osname in ("nt", "posix"):
            with self.subTest(osname=osname):
                with mock.patch.object(
                    upgrade.os, "name", osname
                ), mock.patch.object(
                    upgrade.shutil, "which", return_value=None
                ), mock.patch.object(
                    upgrade.subprocess, "run",
                    return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
                ) as run:
                    upgrade.busy(set())
                argv = run.call_args[0][0]
                if osname == "posix":
                    self.assertEqual(argv, ["ps", "-eo", "pid=,ppid=,args="])
                else:
                    self.assertEqual(argv[0], "powershell")
                    self.assertEqual(
                        argv,
                        ["powershell", "-NoProfile", "-NonInteractive",
                         "-Command", upgrade.LIST_PS],
                    )
                    self.assertIn("$($_.ParentProcessId)", upgrade.LIST_PS)

    def test_t4_cycle_and_bad_ppid(self):
        rows = [
            (50, 51, "sh -c x"),
            (51, 50, "sh -c y"),
            (60, "x", "pl round bad-ppid"),
            (61, 5, "pl gate audit/03"),
        ]
        for osname in ("nt", "posix"):
            with self.subTest(osname=osname):
                if osname == "nt":
                    stdout = "\n".join(
                        "%d\t%s\t%s" % (pid, ppid, cmd) for pid, ppid, cmd in rows
                    )
                else:
                    stdout = "\n".join(
                        "  %d %s %s" % (pid, ppid, cmd) for pid, ppid, cmd in rows
                    )
                with mock.patch.object(
                    upgrade.os, "name", osname
                ), mock.patch.object(
                    upgrade.shutil, "which", return_value=None
                ), mock.patch.object(
                    upgrade.subprocess, "run",
                    return_value=SimpleNamespace(
                        returncode=0, stdout=stdout, stderr=""),
                ):
                    got = upgrade.busy({50})
                self.assertEqual(got, ["61 pl gate audit/03"])

    def test_t5_uv_http_timeout(self):
        with mock.patch.object(
            upgrade.subprocess, "run",
            return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
        ) as run:
            with mock.patch.dict(os.environ, {}):
                os.environ.pop("UV_HTTP_TIMEOUT", None)
                upgrade._uv_run(["uv", "x"])
                passed = run.call_args[1].get("env")
                self.assertIsNotNone(passed)
                self.assertEqual(passed.get("UV_HTTP_TIMEOUT"), "180")
                self.assertNotIn("UV_HTTP_TIMEOUT", os.environ)
        with mock.patch.object(
            upgrade.subprocess, "run",
            return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
        ) as run:
            with mock.patch.dict(os.environ, {"UV_HTTP_TIMEOUT": "45"}):
                upgrade._uv_run(["uv", "x"])
                passed = run.call_args[1].get("env")
                self.assertIsNotNone(passed)
                self.assertEqual(passed.get("UV_HTTP_TIMEOUT"), "45")
                self.assertEqual(os.environ.get("UV_HTTP_TIMEOUT"), "45")

    def test_t6_handoff_and_manual(self):
        text = upgrade.handoff_script(
            "C:\\tools\\uv.exe", "packleader", "9.9.9", [111], "C:\\tmp\\up.log")
        self.assertEqual(
            text.split("\r\n")[1],
            "if not defined UV_HTTP_TIMEOUT set UV_HTTP_TIMEOUT=180")
        with open("docs/manual.md", "r", encoding="utf-8", newline="") as handle:
            manual = handle.read()
        self.assertIn(
            "It lists every running `pl` or `packleader` process (except the one",
            manual)
        self.assertIn("unless `UV_HTTP_TIMEOUT` is set", manual)


if __name__ == "__main__":
    unittest.main()
