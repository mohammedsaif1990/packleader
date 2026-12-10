"""`pl guard-sleep` PreToolUse hook tests for BL-66."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, guard_sleep, rules
from tests.support import temp_dir


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _payload(tool_name, command):
    return json.dumps(
        {"tool_name": tool_name, "tool_input": {"command": command}}
    )


def _deny_payload(out_text):
    lines = out_text.strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    specific = payload["hookSpecificOutput"]
    assert specific["permissionDecision"] == "deny"
    assert specific["hookEventName"] == "PreToolUse"
    return specific


class Bl66GuardSleepTest(unittest.TestCase):
    def test_bl66_t1_denies_long_sleep(self):
        commands = [
            "sleep 60",
            "sleep 690",
            "cd x && sleep 120 && cat y",
            "sleep 2m",
            "(sleep 1500; ls)",
            "for i in 1 2; do sleep 300; done",
            "x=$(sleep 100)",
            "Start-Sleep -Seconds 90",
            "Start-Sleep 600",
            "sleep -s 75",
            "Start-Sleep -Milliseconds 61000",
        ]
        for tool_name in ("Bash", "PowerShell"):
            for command in commands:
                with self.subTest(tool=tool_name, command=command):
                    with mock.patch.dict(os.environ):
                        os.environ.pop("PACKLEADER_NO_GUARD", None)
                        os.environ.pop("PACKLEADER_NO_HOOK", None)
                        out = io.StringIO()
                        code = guard_sleep.run(
                            io.StringIO(_payload(tool_name, command)),
                            out=out,
                        )
                    self.assertEqual(code, 0)
                    text = out.getvalue()
                    self.assertTrue(text.endswith("\n"))
                    specific = _deny_payload(text)
                    self.assertIn(
                        "pl wait", specific["permissionDecisionReason"]
                    )

    def test_bl66_t2_allows(self):
        commands = [
            "sleep 59",
            "sleep 5",
            "sleep 0.5",
            "Start-Sleep -Milliseconds 500",
            "echo sleep 120",
            "git commit -m 'avoid sleep 120'",
            "grep -n sleep file",
            "mysleep 100",
            "python sleeper.py 100",
        ]
        for command in commands:
            with self.subTest(command=command):
                with mock.patch.dict(os.environ):
                    os.environ.pop("PACKLEADER_NO_GUARD", None)
                    os.environ.pop("PACKLEADER_NO_HOOK", None)
                    out = io.StringIO()
                    code = guard_sleep.run(
                        io.StringIO(_payload("Bash", command)), out=out
                    )
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "")
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            out = io.StringIO()
            code = guard_sleep.run(
                io.StringIO(_payload("Read", "sleep 600")), out=out
            )
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "")
        for name, stdin_text in (
            ("empty", ""),
            ("not_json", "not json"),
            ("array", "[]"),
            ("missing_input", json.dumps({"tool_name": "Bash"})),
            (
                "non_string_command",
                json.dumps(
                    {"tool_name": "Bash", "tool_input": {"command": 5}}
                ),
            ),
        ):
            with self.subTest(name=name):
                with mock.patch.dict(os.environ):
                    os.environ.pop("PACKLEADER_NO_GUARD", None)
                    os.environ.pop("PACKLEADER_NO_HOOK", None)
                    out = io.StringIO()
                    code = guard_sleep.run(io.StringIO(stdin_text), out=out)
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "")
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            os.environ["PACKLEADER_NO_GUARD"] = "1"
            out = io.StringIO()
            code = guard_sleep.run(
                io.StringIO(_payload("Bash", "sleep 600")), out=out
            )
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "")

    def test_bl66_t3_longest_sleep(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            self.assertEqual(
                guard_sleep.longest_sleep("sleep 5; sleep 90"), 90
            )
            self.assertEqual(guard_sleep.longest_sleep("sleep 1m"), 60)
            self.assertEqual(
                guard_sleep.longest_sleep("Start-Sleep -m 2500"), 2.5
            )
            self.assertIsNone(guard_sleep.longest_sleep("ls"))

    def test_bl66_t4_ensure_guard_hook(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            with temp_dir(prefix="pl-test-guard-t4a-") as tmp:
                home = Path(tmp)
                with mock.patch(
                    "pathlib.Path.home", return_value=home
                ):
                    self.assertEqual(rules.ensure_guard_hook(), "skipped")
                    self.assertFalse((home / ".claude").exists())
            with temp_dir(prefix="pl-test-guard-t4b-") as tmp:
                home = Path(tmp)
                (home / ".claude").mkdir()
                settings = home / ".claude" / "settings.json"
                _write(
                    settings,
                    json.dumps(
                        {
                            "hooks": {
                                "Stop": [
                                    {
                                        "hooks": [
                                            {
                                                "type": "command",
                                                "command": "pl nag || exit 0",
                                                "timeout": 120,
                                            }
                                        ]
                                    }
                                ]
                            }
                        },
                        indent=2,
                    )
                    + "\n",
                )
                with mock.patch(
                    "pathlib.Path.home", return_value=home
                ):
                    self.assertEqual(rules.ensure_guard_hook(), "added")
                    self.assertEqual(rules.ensure_guard_hook(), "present")
                    data = json.loads(
                        _read_bytes(settings).decode("utf-8")
                    )
                    self.assertEqual(
                        data["hooks"]["PreToolUse"][0],
                        {
                            "matcher": "Bash|PowerShell",
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "pl guard-sleep || exit 0",
                                    "timeout": 30,
                                }
                            ],
                        },
                    )
                    self.assertEqual(
                        data["hooks"]["Stop"][0]["hooks"][0],
                        {
                            "type": "command",
                            "command": "pl nag || exit 0",
                            "timeout": 120,
                        },
                    )

    def test_bl66_t5_entry_registers_guard(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            with temp_dir(prefix="pl-test-guard-t5-") as tmp:
                home = Path(tmp)
                (home / ".claude").mkdir()
                with mock.patch(
                    "pathlib.Path.home", return_value=home
                ):
                    with mock.patch.object(
                        cli.install_check, "status", return_value="release"
                    ):
                        out, err = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(out):
                            with contextlib.redirect_stderr(err):
                                code = cli.entry(["rules", "show"])
                self.assertEqual(code, 0)
                settings = home / ".claude" / "settings.json"
                data = json.loads(
                    _read_bytes(settings).decode("utf-8")
                )
                self.assertEqual(
                    data["hooks"]["PreToolUse"][0],
                    {
                        "matcher": "Bash|PowerShell",
                        "hooks": [
                            {
                                "type": "command",
                                "command": "pl guard-sleep || exit 0",
                                "timeout": 30,
                            }
                        ],
                    },
                )
                err_text = err.getvalue()
                self.assertLess(
                    err_text.index("added a Stop hook"),
                    err_text.index("added a PreToolUse hook"),
                )
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ["PACKLEADER_NO_HOOK"] = "1"
            with temp_dir(prefix="pl-test-guard-t5b-") as tmp:
                home = Path(tmp)
                (home / ".claude").mkdir()
                with mock.patch(
                    "pathlib.Path.home", return_value=home
                ):
                    with mock.patch.object(
                        cli.install_check, "status", return_value="release"
                    ):
                        out, err = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(out):
                            with contextlib.redirect_stderr(err):
                                code = cli.entry(["rules", "show"])
                    self.assertEqual(code, 0)
                self.assertFalse(
                    (home / ".claude" / "settings.json").exists()
                )

    def test_bl66_t6_cli_guard_sleep(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_GUARD", None)
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            stdin_text = json.dumps(
                {"tool_name": "Bash", "tool_input": {"command": "sleep 900"}}
            )
            with mock.patch.object(sys, "stdin", io.StringIO(stdin_text)):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(["guard-sleep"])
            self.assertEqual(code, 0)
            _deny_payload(out.getvalue())


if __name__ == "__main__":
    unittest.main()
