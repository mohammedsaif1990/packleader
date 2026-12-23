"""BL-182 size routing and long-script behaviour (audit/225)."""

import os
import subprocess
import unittest
from unittest import mock

from packleader import remote_win
from packleader.jobs import JobError
from tests.test_remote_win import FAKE_HOST, _FakeCwd


def _filler(size):
    return "\n# " + "x" * size


def _sent(text):
    calls = []

    def _fake(argv=None, **kwargs):
        cmd = argv[-1] if argv else kwargs.get("args")[-1]
        noted = kwargs.get("input")
        calls.append((cmd, noted))
        if noted is not None:
            out = b"ok\n"
        else:
            out = "ok\n"
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr=out[:0])

    with mock.patch.object(remote_win.subprocess, "run", side_effect=_fake):
        try:
            remote_win.run_ps("far", text)
        except JobError as exc:
            return calls, str(exc)
    return calls, ""


class Bl182SizeTest(unittest.TestCase):
    def test_bl182_t1_size_picks_the_way(self):
        ways = []
        last_command = None
        last_stdin = None
        for size in range(0, 24000, 50):
            calls, err = _sent("Write-Output ok" + _filler(size))
            if err:
                self.assertEqual(calls, [])
                self.assertRegex(
                    err, r"^ssh far: remote command too long \(\d+ chars\)$"
                )
                ways.append("refused")
            else:
                self.assertEqual(len(calls), 1)
                cmd, noted = calls[0]
                self.assertLessEqual(len(cmd), 8000)
                if noted is None:
                    ways.append("command")
                    last_command = size
                else:
                    if isinstance(noted, str):
                        raw = noted.encode("utf-8")
                    else:
                        raw = noted
                    self.assertLessEqual(len(raw), 30000)
                    self.assertEqual(raw.count(b"\n"), 1)
                    self.assertTrue(raw.endswith(b"\n"))
                    ways.append("input")
                    last_stdin = size
        self.assertIn("command", ways)
        self.assertIn("input", ways)
        self.assertIn("refused", ways)
        order = {"command": 0, "input": 1, "refused": 2}
        codes = [order[w] for w in ways]
        self.assertEqual(codes, sorted(codes))
        self.assertGreater(last_command, 2500)
        self.assertGreater(last_stdin, 21000)


@unittest.skipUnless(os.name == "nt", "needs PowerShell")
class Bl182RunTest(unittest.TestCase):
    def test_bl182_t2_long_script_runs_the_same(self):
        scripts = [
            ("Write-Output hello", "hello"),
            ("Write-Output ([int][char]'\u00e9')", "233"),
            ("& cmd /c exit 3\nWrite-Output \"rc=$LASTEXITCODE\"", "rc=3"),
            ("Write-Output (Split-Path $d -Leaf)", "jobs"),
        ]
        for text, want in scripts:
            for size in (0, 6000, 20000):
                with self.subTest(text=text, size=size):
                    with _FakeCwd(self):
                        out = remote_win.run_ps(
                            FAKE_HOST,
                            text + _filler(size),
                            limit_s=60,
                        )
                    self.assertEqual(out, want)


if __name__ == "__main__":
    unittest.main()
