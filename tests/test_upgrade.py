"""Tests for pl upgrade check (BL-30c-1, round 1). Patches only: no real network."""

from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from packleader import cli, upgrade


def _nt_stdout(cmds):
    return "\n".join("%d\t1\t%s" % (pid, cmd) for pid, cmd in cmds)


def _posix_stdout(cmds):
    return "\n".join("  %d     1 %s" % (pid, cmd) for pid, cmd in cmds)


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(upgrade, "RECHECK_S", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_bl30c1_t1_busy_scan(self):
        long_cmd = "python -m packleader wait j3" + "x" * 200
        cmds = [
            (10, "python -m packleader._jobrun X j1"),
            (11, "C:\\b\\pl.exe wait j1"),
            (12, "rh.exe review --pr 3"),
            (13, "notepad"),
            (99, "pl.exe watch j2"),
            (14, "powershell ... Get-CimInstance ... pl.exe wait"),
            (15, long_cmd),
        ]
        for osname, stdout in (
            ("nt", _nt_stdout(cmds)),
            ("posix", _posix_stdout(cmds)),
        ):
            with self.subTest(osname=osname):
                with mock.patch.object(
                    upgrade.os, "name", osname
                ), mock.patch.object(
                    upgrade.shutil, "which", return_value=None
                ), mock.patch.object(
                    upgrade.subprocess, "run",
                    return_value=SimpleNamespace(
                        returncode=0, stdout=stdout, stderr=""),
                ) as run:
                    got = upgrade.busy({99})
                pids = sorted(
                    int(line.split(None, 1)[0]) for line in got)
                self.assertEqual(pids, [10, 11, 12, 15])
                for line in got:
                    if line.startswith("15 "):
                        self.assertEqual(
                            line, "15 " + long_cmd[:120])
                        self.assertLessEqual(
                            len(line.split(None, 1)[1]), 120)
                argv = run.call_args[0][0]
                if osname == "nt":
                    self.assertEqual(argv[0], "powershell")
                    self.assertIn(upgrade.LIST_PS, argv)
                else:
                    self.assertEqual(
                        argv, ["ps", "-eo", "pid=,ppid=,args="])

    def test_bl30c1_t2_lister_failure(self):
        with mock.patch.object(
            upgrade.subprocess, "run", side_effect=OSError("nope")
        ), mock.patch.object(
            upgrade.shutil, "which", return_value=None
        ):
            got = upgrade.busy(set())
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("?"))
        self.assertIn("nope", got[0])

    def test_bl30c1_t3_rh_running(self):
        def fake_run(argv, **kwargs):
            if argv and argv[0] in ("powershell", "ps"):
                return SimpleNamespace(
                    returncode=0, stdout="", stderr="")
            return SimpleNamespace(
                returncode=fake_run.rc, stdout="", stderr="")

        for rc, present in ((1, True), (0, False)):
            with self.subTest(rc=rc):
                fake_run.rc = rc
                with mock.patch.object(
                    upgrade.shutil, "which",
                    return_value="/bin/rh",
                ), mock.patch.object(
                    upgrade.subprocess, "run",
                    side_effect=fake_run,
                ) as run:
                    got = upgrade.busy(set())
                rh_calls = [
                    c for c in run.call_args_list
                    if len(c[0][0]) > 1 and c[0][0][1] == "running"
                ]
                self.assertTrue(rh_calls)
                self.assertEqual(
                    "rh: a review or distillation is running" in got,
                    present,
                )
        with mock.patch.object(
            upgrade.shutil, "which", return_value=None
        ), mock.patch.object(
            upgrade.subprocess, "run",
            return_value=SimpleNamespace(
                returncode=0, stdout="", stderr=""),
        ) as run:
            upgrade.busy(set())
        for c in run.call_args_list:
            self.assertNotIn("running", c[0][0])

    def test_bl30c1_t4_index(self):
        payload = {"files": [
            {"filename": "packleader-0.0.9-py3-none-any.whl"},
        ]}
        raw = json.dumps(payload).encode("utf-8")
        with mock.patch.object(
            upgrade.urllib.request, "urlopen",
            side_effect=lambda *a, **k: io.BytesIO(raw),
        ):
            self.assertTrue(upgrade.in_index("packleader", "0.0.9"))
            self.assertFalse(upgrade.in_index("packleader", "0.0.10"))
        version_payload = {"info": {"version": "0.0.9"}}
        version_raw = json.dumps(version_payload).encode("utf-8")
        with mock.patch.object(
            upgrade.urllib.request, "urlopen",
            return_value=io.BytesIO(version_raw),
        ):
            self.assertEqual(upgrade.latest("packleader"), "0.0.9")
        with mock.patch.object(
            upgrade.urllib.request, "urlopen", side_effect=OSError("down")
        ):
            with self.assertRaises(upgrade.UpgradeError):
                upgrade.in_index("packleader", "0.0.9")

    def test_bl30c1_t5_cli_free_ready(self):
        with mock.patch.object(
            upgrade, "latest", return_value="0.0.9"
        ), mock.patch.object(
            upgrade, "busy", return_value=[]
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["upgrade", "check"])
            out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("busy: none", out)
        self.assertIn("index: ready", out)

    def test_bl30c1_t5_cli_busy(self):
        with mock.patch.object(
            upgrade, "latest", return_value="0.0.9"
        ), mock.patch.object(
            upgrade, "busy", return_value=["10 python -m packleader wait j"]
        ), mock.patch.object(
            upgrade, "in_index", return_value=True
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["upgrade", "check"])
        self.assertEqual(rc, 3)

    def test_bl30c1_t5_cli_not_ready(self):
        with mock.patch.object(
            upgrade, "latest", return_value="0.0.9"
        ), mock.patch.object(
            upgrade, "busy", return_value=[]
        ), mock.patch.object(
            upgrade, "in_index", return_value=False
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["upgrade", "check"])
            out = buf.getvalue()
        self.assertEqual(rc, 4)
        self.assertIn("not in the PyPI index yet", out)

    def test_bl30c1_t5_cli_error(self):
        with mock.patch.object(
            upgrade, "latest",
            side_effect=upgrade.UpgradeError("pypi: down"),
        ):
            buf = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(buf):
                with contextlib.redirect_stderr(err):
                    rc = cli.main(["upgrade", "check"])
        self.assertEqual(rc, 2)
        self.assertIn("packleader: error:", err.getvalue())


if __name__ == "__main__":
    unittest.main()
