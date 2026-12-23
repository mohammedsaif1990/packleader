"""Tests for BL-168: upgrade check ignores short hooks and can wait."""

from __future__ import annotations

import contextlib
import io
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from packleader import cli, upgrade


def _look(*rows):
    lines = []
    for row in rows:
        if isinstance(row, str):
            pid, cmd = 10, row
        else:
            pid, cmd = row
        lines.append("%d 1 %s" % (pid, cmd))
    return SimpleNamespace(returncode=0, stdout="\n".join(lines), stderr="")


def _run_cli(argv):
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, buf.getvalue(), err.getvalue()


def _busy(looks):
    with mock.patch.object(
        upgrade.shutil, "which", return_value=None
    ), mock.patch.object(
        upgrade.subprocess, "run", side_effect=list(looks)
    ) as run, mock.patch.object(
        time, "sleep"
    ) as slp:
        got = upgrade.busy({99})
    pauses = slp.call_count
    assert run.call_count == pauses + 1, (run.call_count, pauses)
    for c in slp.call_args_list:
        assert c[0][0] == upgrade.RECHECK_S, c
    return got, pauses


def _check(argv, busy, installed="0.0.1", clock=None, index=None):
    argv = list(argv)
    if not argv or argv[0] != "upgrade":
        argv = ["upgrade"] + argv
    if clock is None:
        clock = [0.0] * 9
    if index is None:
        index = [True] * 9
    with mock.patch.object(
        upgrade, "latest", return_value="1.2.3"
    ), mock.patch.object(
        upgrade, "installed", return_value=installed
    ), mock.patch.object(
        upgrade, "last_handoff", return_value=None
    ), mock.patch.object(
        upgrade, "in_index", side_effect=list(index)
    ), mock.patch.object(
        upgrade, "busy", side_effect=list(busy)
    ), mock.patch.object(
        time, "monotonic", side_effect=list(clock)
    ), mock.patch.object(
        time, "sleep"
    ) as slp:
        buf = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        out = buf.getvalue()
        errv = err.getvalue()
    return code, out, errv, slp.call_count


def _lines_in_order(out, wants):
    pos = -1
    for want in wants:
        nxt = out.find(want)
        assert nxt is not None and nxt >= 0, (want, out)
        assert nxt > pos, (want, out)
        pos = nxt


class Bl168Test(unittest.TestCase):
    def test_bl168_t1_only_what_stays_is_busy(self):
        cases = [
            ("empty", [_look()], [], 0),
            ("nag-once", [_look((10, "pl nag")), _look()], [], 1),
            (
                "hook-and-wait",
                [
                    _look((10, "pl nag"), (12, "pl wait j1")),
                    _look((11, "pl guard-sleep"), (12, "pl wait j1")),
                ],
                ["12 pl wait j1"],
                1,
            ),
            (
                "pid-reuse",
                [
                    _look((10, "pl nag")),
                    _look((10, "pl round a")),
                    _look((10, "pl round a")),
                ],
                ["10 pl round a"],
                2,
            ),
            (
                "new-each-look",
                [
                    _look((10, "pl wait j1")),
                    _look((11, "pl wait j2")),
                    _look((12, "pl wait j3")),
                    _look((13, "pl wait j4")),
                ],
                ["13 pl wait j4"],
                3,
            ),
            (
                "second-look-fails",
                [_look((12, "pl wait j1")), OSError("nope")],
                ["?  cannot list processes: nope"],
                1,
            ),
        ]
        for name, looks, want, pauses in cases:
            with self.subTest(name=name):
                got, n = _busy(looks)
                self.assertEqual(got, want)
                self.assertEqual(n, pauses)

    def test_bl168_t2_check_waits(self):
        with self.subTest(name="busy-twice-then-free"):
            code, out, err, pauses = _check(
                ["check", "--wait", "5"],
                busy=[["12 pl wait j1"], ["12 pl wait j1"], []],
            )
            self.assertEqual(code, 0)
            self.assertEqual(pauses, 2)
            _lines_in_order(out, [
                "tool: packleader 0.0.1 -> 1.2.3",
                "waiting: busy",
                "busy: none",
                "index: ready",
            ])
        with self.subTest(name="busy-at-deadline"):
            code, out, err, pauses = _check(
                ["check", "--wait", "5"],
                busy=[["12 pl wait j1"], ["12 pl wait j1"]],
                clock=[0.0, 100.0, 300.0],
            )
            self.assertEqual(code, 3)
            self.assertEqual(pauses, 1)
            first = out.splitlines()[0]
            self.assertEqual(first, "tool: packleader 0.0.1 -> 1.2.3")
            _lines_in_order(out, [
                "waiting: busy",
                "busy:",
                "  12 pl wait j1",
                "index: ready",
            ])
        with self.subTest(name="index-not-ready-then-ready"):
            code, out, err, pauses = _check(
                ["check", "--wait", "5"],
                busy=[["12 pl wait j1"], [], [], []],
                index=[False, False, True],
            )
            self.assertEqual(code, 0)
            self.assertEqual(pauses, 3)
            first = out.splitlines()[0]
            self.assertEqual(first, "tool: packleader 0.0.1 -> 1.2.3")
            _lines_in_order(out, [
                "waiting: busy",
                "waiting: index",
                "busy: none",
                "index: ready",
            ])

    def test_bl168_t3_check_does_not_wait(self):
        with self.subTest(name="plain-check"):
            code, out, err, pauses = _check(
                ["check"], busy=[["12 pl wait j1"]])
            self.assertEqual(code, 3)
            self.assertEqual(pauses, 0)
            self.assertNotIn("waiting:", out)
        with self.subTest(name="wait-when-installed"):
            code, out, err, pauses = _check(
                ["check", "--wait", "5"],
                busy=[["12 pl wait j1"]],
                installed="1.2.3",
            )
            self.assertEqual(code, 3)
            self.assertEqual(pauses, 0)
            self.assertNotIn("waiting:", out)
        with self.subTest(name="negative-wait"):
            code, out, err, pauses = _check(
                ["check", "--wait", "-1"], busy=[["12 pl wait j1"]])
            self.assertEqual(code, 2)
            self.assertIn("packleader: error: --wait must be >= 0", err)

    def test_bl168_t4_install_refuses_at_once(self):
        code, out, err, pauses = _check(
            ["install"], busy=[["12 pl wait j1"]])
        self.assertEqual(code, 3)
        self.assertEqual(pauses, 0)
        self.assertEqual(out.splitlines(), ["busy:", "  12 pl wait j1"])


if __name__ == "__main__":
    unittest.main()
