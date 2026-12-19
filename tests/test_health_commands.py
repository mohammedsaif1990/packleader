"""`pl health` slash commands and two fixes (BL-89b, round 1)."""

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


def _transcript(home, name, cwd, blocks):
    today = datetime.now(timezone.utc).date().isoformat()
    content = [{"type": "text", "text": "**Done:** x"}] + blocks
    record = {
        "type": "assistant",
        "cwd": cwd,
        "timestamp": today + "T10:00:00Z",
        "uuid": "u-" + name,
        "message": {"id": "m-" + name, "content": content, "usage": {}},
    }
    path = Path(home) / ".claude" / "projects" / name / "s.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")
    return path


def _session_hook():
    return json.dumps(
        {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "pl rules show"}]}]}}
    ) + "\n"


class SessionStartHookTest(unittest.TestCase):
    def test_bl89b_t1_session_start_hook_counts(self):
        with temp_dir(prefix="pl-test-b1a-") as tmp:
            with temp_dir(prefix="pl-test-b1a-home-") as home:
                root = os.path.join(tmp, "app")
                os.makedirs(root)
                _write(Path(home) / ".claude" / "settings.json", _session_hook())
                missing = os.path.join(tmp, "missing")
                data = health.collect(root, home=home, transcripts=missing)
                self.assertIn("rules-project", data["ok"])
                self.assertEqual(
                    [item for item in data["findings"] if item["id"] == "rules-project"],
                    [],
                )
        with temp_dir(prefix="pl-test-b1b-") as tmp:
            with temp_dir(prefix="pl-test-b1b-home-") as home:
                root = os.path.join(tmp, "app")
                os.makedirs(root)
                missing = os.path.join(tmp, "missing")
                data = health.collect(root, home=home, transcripts=missing)
                found = [item for item in data["findings"] if item["id"] == "rules-project"]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["level"], "fail")
        with temp_dir(prefix="pl-test-b1c-") as tmp:
            with temp_dir(prefix="pl-test-b1c-home-") as home:
                root = os.path.join(tmp, "app")
                os.makedirs(root)
                bad = rules.render(*rules.notes_paths()).replace("v11", "v1")
                _write(Path(root) / "CLAUDE.md", bad + "\n")
                _write(Path(home) / ".claude" / "settings.json", _session_hook())
                missing = os.path.join(tmp, "missing")
                data = health.collect(root, home=home, transcripts=missing)
                found = [item for item in data["findings"] if item["id"] == "rules-project"]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["level"], "warn")


class SleepExactTest(unittest.TestCase):
    def test_bl89b_t2_sleep_count_is_exact(self):
        with temp_dir(prefix="pl-test-b2-") as tmp:
            with temp_dir(prefix="pl-test-b2-home-") as home:
                root = os.path.join(tmp, "app")
                os.makedirs(root)
                _transcript(home, "one", str(root), [])
                _transcript(
                    home,
                    "two",
                    str(os.path.join(tmp, "app-extra")),
                    [
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Bash",
                            "input": {"command": "sleep 120"},
                        }
                    ],
                )
                data = health.collect(root, home=home)
                self.assertIn("sessions-no-sleep", data["ok"])
                self.assertEqual(
                    [item for item in data["findings"] if item["id"] == "sessions-sleep"],
                    [],
                )
                _transcript(
                    home,
                    "three",
                    str(root),
                    [
                        {
                            "type": "tool_use",
                            "id": "t2",
                            "name": "Bash",
                            "input": {"command": "sleep 120"},
                        }
                    ],
                )
                data = health.collect(root, home=home)
                found = [item for item in data["findings"] if item["id"] == "sessions-sleep"]
                self.assertEqual(len(found), 1)
                self.assertTrue(found[0]["what"].startswith("1 long sleep"))


class InstallCommandsTest(unittest.TestCase):
    def test_bl89b_t3_install_commands(self):
        with temp_dir(prefix="pl-test-b3a-") as home:
            result = health.install_commands(home)
            self.assertEqual(result, {"pl-health.md": "skipped", "pl-fix.md": "skipped", "pl-config.md": "skipped", "pl-drive.md": "skipped"})
            self.assertFalse((Path(home) / ".claude").exists())
        with temp_dir(prefix="pl-test-b3b-") as home:
            (Path(home) / ".claude").mkdir(parents=True, exist_ok=True)
            result = health.install_commands(home)
            self.assertEqual(result, {"pl-health.md": "created", "pl-fix.md": "created", "pl-config.md": "created", "pl-drive.md": "created"})
            health_path = Path(home) / ".claude" / "commands" / "pl-health.md"
            fix_path = Path(home) / ".claude" / "commands" / "pl-fix.md"
            health_text = health_path.read_text(encoding="utf-8")
            fix_text = fix_path.read_text(encoding="utf-8")
            self.assertTrue(health_text.startswith("---\ndescription:"))
            self.assertTrue(fix_text.startswith("---\ndescription:"))
            self.assertIn("pl health", health_text)
            self.assertIn("--json", health_text)
            self.assertIn("pl health", fix_text)
            self.assertIn("approve", fix_text)
            result = health.install_commands(home)
            self.assertEqual(result, {"pl-health.md": "unchanged", "pl-fix.md": "unchanged", "pl-config.md": "unchanged", "pl-drive.md": "unchanged"})
            _write(health_path, "old")
            result = health.install_commands(home)
            self.assertEqual(result, {"pl-health.md": "updated", "pl-fix.md": "unchanged", "pl-config.md": "unchanged", "pl-drive.md": "unchanged"})
            self.assertEqual(health_path.read_text(encoding="utf-8"), health.HEALTH_COMMAND_TEXT)


class CliInstallCommandsTest(unittest.TestCase):
    def test_bl89b_t4_cli_install_commands(self):
        with temp_dir(prefix="pl-test-b4-") as home:
            (Path(home) / ".claude").mkdir(parents=True, exist_ok=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["health", "--install-commands", "--home", home])
            self.assertEqual(code, 0)
            self.assertEqual(
                out.getvalue().splitlines(),
                ["pl-health.md: created", "pl-fix.md: created", "pl-config.md: created", "pl-drive.md: created"],
            )
            found = set()
            for path in Path(home).rglob("*"):
                if path.is_file():
                    found.add(str(path.relative_to(Path(home))).replace(os.sep, "/"))
            self.assertEqual(
                found,
                {".claude/commands/pl-health.md", ".claude/commands/pl-fix.md", ".claude/commands/pl-config.md", ".claude/commands/pl-drive.md"},
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(
                    ["health", "--install-commands", "--days", "0", "--home", home]
                )
            self.assertEqual(code, 2)


class DotRootTest(unittest.TestCase):
    def test_bl89b_t5_dot_root_resolves(self):
        with temp_dir(prefix="pl-test-b5-") as tmp:
            with temp_dir(prefix="pl-test-b5-home-") as home:
                root = os.path.join(tmp, "app")
                os.makedirs(root)
                _transcript(
                    home,
                    "one",
                    str(root),
                    [
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Bash",
                            "input": {"command": "sleep 120"},
                        }
                    ],
                )
                previous = os.getcwd()
                os.chdir(root)
                try:
                    self.assertEqual(health._project_name("."), "app")
                    data = health.collect(".", home=home)
                finally:
                    os.chdir(previous)
                found = [item for item in data["findings"] if item["id"] == "sessions-sleep"]
                self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()
