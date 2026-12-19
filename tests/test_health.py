"""`pl health` shared check (BL-89a, round 1)."""

import contextlib
import io
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path

from packleader import cli, health, rules
from tests.support import temp_dir


def _write(path, text):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _block():
    return rules.render(*rules.notes_paths())


def _hooks():
    return json.dumps(
        {
            "hooks": {
                "Stop": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": rules.NAG_COMMAND,
                                "timeout": 120,
                            }
                        ]
                    }
                ],
                "PreToolUse": [
                    {
                        "matcher": "Bash|PowerShell",
                        "hooks": [
                            {
                                "type": "command",
                                "command": rules.GUARD_COMMAND,
                                "timeout": 30,
                            }
                        ],
                    },
                    {
                        "matcher": "AskUserQuestion",
                        "hooks": [
                            {
                                "type": "command",
                                "command": rules.ASK_COMMAND,
                                "timeout": 30,
                            }
                        ],
                    },
                ],
            }
        },
        indent=2,
    ) + "\n"


def _write_transcript(home, root, final_text, extra_blocks=None):
    today = datetime.now(timezone.utc).date().isoformat()
    content = [{"type": "text", "text": final_text}]
    if extra_blocks:
        content.extend(extra_blocks)
    record = {
        "type": "assistant",
        "cwd": str(root),
        "timestamp": today + "T10:00:00Z",
        "uuid": "u1",
        "message": {"id": "m1", "content": content, "usage": {}},
    }
    path = Path(home) / ".claude" / "projects" / "p" / "s.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")
    return path


def _snapshot(base):
    found = {}
    root = Path(base)
    if not root.is_dir():
        return found
    for path in sorted(root.rglob("*")):
        try:
            if path.is_file():
                with open(path, "rb") as handle:
                    found[str(path)] = handle.read()
        except OSError:
            continue
    return found


class RulesProjectTest(unittest.TestCase):
    def test_bl89a_t1_rules_project(self):
        with temp_dir(prefix="pl-test-h1a-") as tmp:
            with temp_dir(prefix="pl-test-h1a-home-") as home:
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                found = [
                    item for item in data["findings"]
                    if item["id"] == "rules-project"
                ]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["level"], "fail")
                self.assertIn("pl rules install", found[0]["fix"])
        with temp_dir(prefix="pl-test-h1b-") as tmp:
            with temp_dir(prefix="pl-test-h1b-home-") as home:
                _write(Path(tmp) / "CLAUDE.md", _block() + "\n")
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                self.assertIn("rules-project", data["ok"])
        with temp_dir(prefix="pl-test-h1c-") as tmp:
            with temp_dir(prefix="pl-test-h1c-home-") as home:
                bad = _block().replace("v11", "v1").replace(
                    "Keep tokens low", "Keep tokens high"
                )
                _write(Path(tmp) / "CLAUDE.md", bad + "\n")
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                found = [
                    item for item in data["findings"]
                    if item["id"] == "rules-project"
                ]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["level"], "warn")


class HooksTest(unittest.TestCase):
    def test_bl89a_t2_hooks(self):
        with temp_dir(prefix="pl-test-h2a-") as tmp:
            with temp_dir(prefix="pl-test-h2a-home-") as home:
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                by_id = {item["id"]: item for item in data["findings"]}
                self.assertIn("hook-nag", by_id)
                self.assertIn("hook-guard", by_id)
                self.assertEqual(by_id["hook-nag"]["level"], "warn")
                self.assertEqual(by_id["hook-guard"]["level"], "warn")
        with temp_dir(prefix="pl-test-h2b-") as tmp:
            with temp_dir(prefix="pl-test-h2b-home-") as home:
                _write(
                    Path(home) / ".claude" / "settings.json", _hooks()
                )
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                self.assertIn("hook-nag", data["ok"])
                self.assertIn("hook-guard", data["ok"])
        with temp_dir(prefix="pl-test-h2c-") as tmp:
            with temp_dir(prefix="pl-test-h2c-home-") as home:
                only_stop = json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": rules.NAG_COMMAND,
                                            "timeout": 120,
                                        }
                                    ]
                                }
                            ]
                        }
                    },
                    indent=2,
                ) + "\n"
                _write(
                    Path(home) / ".claude" / "settings.json", only_stop
                )
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertIn("hook-guard", ids)
                self.assertNotIn("hook-nag", ids)
                self.assertIn("hook-nag", data["ok"])


class ConflictsTest(unittest.TestCase):
    def test_bl89a_t3_conflicts(self):
        with temp_dir(prefix="pl-test-h3a-") as tmp:
            with temp_dir(prefix="pl-test-h3a-home-") as home:
                path = Path(tmp) / "CLAUDE.md"
                _write(
                    path,
                    _block()
                    + "\nAlways upgrade pl on your own when a new one is out.\n",
                )
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                found = [
                    item for item in data["findings"]
                    if item["id"] == "conflict:auto-upgrade"
                ]
                self.assertEqual(len(found), 1)
                self.assertTrue(
                    found[0]["what"].startswith(str(path) + ":")
                )
        with temp_dir(prefix="pl-test-h3b-") as tmp:
            with temp_dir(prefix="pl-test-h3b-home-") as home:
                inside = _block().replace(
                    rules.END,
                    "Always upgrade pl on your own when a new one is out.\n"
                    + rules.END,
                )
                _write(Path(tmp) / "CLAUDE.md", inside + "\n")
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertNotIn("conflict:auto-upgrade", ids)
        with temp_dir(prefix="pl-test-h3c-") as tmp:
            with temp_dir(prefix="pl-test-h3c-home-") as home:
                _write(Path(tmp) / "CLAUDE.md", _block() + "\n")
                _write(
                    Path(home) / ".claude" / "CLAUDE.md",
                    "Use sleep 30 in a loop to poll the build.\n",
                )
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertIn("conflict:poll-sleep", ids)
        with temp_dir(prefix="pl-test-h3d-") as tmp:
            with temp_dir(prefix="pl-test-h3d-home-") as home:
                _write(Path(tmp) / "CLAUDE.md", _block() + "\n")
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                self.assertIn("claude-md-conflicts", data["ok"])


class SessionsTest(unittest.TestCase):
    def test_bl89a_t4_sessions(self):
        with temp_dir(prefix="pl-test-h4a-") as tmp:
            with temp_dir(prefix="pl-test-h4a-home-") as home:
                _write_transcript(home, tmp, "all fine")
                data = health.collect(tmp, home=home, days=7)
                found = [
                    item for item in data["findings"]
                    if item["id"] == "sessions-footer"
                ]
                self.assertEqual(len(found), 1)
                self.assertIn("1 of 1", found[0]["what"])
        with temp_dir(prefix="pl-test-h4b-") as tmp:
            with temp_dir(prefix="pl-test-h4b-home-") as home:
                _write_transcript(
                    home, tmp, "**Done:** x\n**Ongoing:** y\n**Left:** z"
                )
                data = health.collect(tmp, home=home, days=7)
                self.assertIn("sessions-footer", data["ok"])
        with temp_dir(prefix="pl-test-h4c-") as tmp:
            with temp_dir(prefix="pl-test-h4c-home-") as home:
                _write_transcript(
                    home,
                    tmp,
                    "all fine",
                    extra_blocks=[
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Bash",
                            "input": {"command": "sleep 120"},
                        }
                    ],
                )
                data = health.collect(tmp, home=home, days=7)
                found = [
                    item for item in data["findings"]
                    if item["id"] == "sessions-sleep"
                ]
                self.assertEqual(len(found), 1)
                self.assertTrue(found[0]["what"].startswith("1 long sleep"))


class NeverRaisesTest(unittest.TestCase):
    def test_bl89a_t5_never_raises(self):
        with temp_dir(prefix="pl-test-h5-") as tmp:
            with temp_dir(prefix="pl-test-h5-home-") as home:
                target = Path(tmp) / "CLAUDE.md"
                target.mkdir(parents=True, exist_ok=True)
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=7
                )
                self.assertIn("root", data)
                self.assertIn("findings", data)
                self.assertIn("ok", data)
                ids = [item["id"] for item in data["findings"]] + list(
                    data["ok"]
                )
                self.assertFalse(
                    any(str(item).startswith("sessions") for item in ids)
                )


class CliAndReadOnlyTest(unittest.TestCase):
    def test_bl89a_t6_cli_and_read_only(self):
        with temp_dir(prefix="pl-test-h6-") as tmp:
            with temp_dir(prefix="pl-test-h6-home-") as home:
                missing = os.path.join(tmp, "missing")
                before = dict(_snapshot(tmp))
                before.update(_snapshot(home))
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        [
                            "health",
                            "--root",
                            tmp,
                            "--home",
                            home,
                            "--dir",
                            missing,
                            "--json",
                        ]
                    )
                self.assertEqual(code, 1)
                payload = json.loads(out.getvalue())
                self.assertEqual(
                    payload["findings"][0]["id"], "rules-project"
                )
                after = dict(_snapshot(tmp))
                after.update(_snapshot(home))
                self.assertEqual(before, after)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = cli.main(
                        [
                            "health",
                            "--root",
                            tmp,
                            "--home",
                            home,
                            "--dir",
                            missing,
                            "--days",
                            "0",
                        ]
                    )
                self.assertEqual(code, 2)
        with temp_dir(prefix="pl-test-h6b-") as tmp:
            with temp_dir(prefix="pl-test-h6b-home-") as home:
                _write(Path(tmp) / "CLAUDE.md", _block() + "\n")
                _write(
                    Path(home) / ".claude" / "settings.json", _hooks()
                )
                missing = os.path.join(tmp, "missing")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        [
                            "health",
                            "--root",
                            tmp,
                            "--home",
                            home,
                            "--dir",
                            missing,
                        ]
                    )
                self.assertEqual(code, 0)
                first = out.getvalue().splitlines()[0]
                self.assertTrue(first.startswith("pl health: 0 finding(s)"))


if __name__ == "__main__":
    unittest.main()
