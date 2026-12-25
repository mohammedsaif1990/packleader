"""`/pl-drive` slash command and rules v11 (BL-148f)."""

import contextlib
import io
import unittest
from pathlib import Path

from packleader import cli, health, rules
from tests.support import temp_dir


class Bl148fDriveCommandTest(unittest.TestCase):
    def test_t1_install_commands_writes_pl_drive(self):
        with temp_dir(prefix="pl-test-148f-t1-") as home:
            (Path(home) / ".claude").mkdir(parents=True, exist_ok=True)
            result = health.install_commands(home)
            self.assertEqual(result.get("pl-drive.md"), "created")
            target = Path(home) / ".claude" / "commands" / "pl-drive.md"
            self.assertEqual(target.read_text(encoding="utf-8"), health.DRIVE_COMMAND_TEXT)
            result = health.install_commands(home)
            self.assertEqual(result.get("pl-drive.md"), "unchanged")
            target.write_text("old", encoding="utf-8", newline="\n")
            result = health.install_commands(home)
            self.assertEqual(result.get("pl-drive.md"), "updated")
            self.assertEqual(target.read_text(encoding="utf-8"), health.DRIVE_COMMAND_TEXT)

    def test_t2_drive_text_shape(self):
        text = health.DRIVE_COMMAND_TEXT
        self.assertTrue(text.startswith("---\ndescription:"))
        self.assertIn("argument-hint:", text)
        self.assertIn("pl drive next BATCH_DIR --root .", text)
        self.assertIn("pl drive WORD BATCH_DIR", text)
        self.assertIn("drive all folders side by side", text)
        self.assertIn("for that folder again", text)
        self.assertIn("one heavy build per host", text)
        self.assertIn("next: done", text)
        self.assertIn("next: stopped", text)
        self.assertIn("shell metacharacter", text)
        self.assertIn("Never ask the owner for a go", text)
        self.assertIn("If `pl` is not found, say so.", text)
        self.assertTrue(text.isascii())
        for line in text.splitlines(keepends=True):
            self.assertTrue(line.endswith("\n"))

    def test_t3_cli_prints_four_lines_and_help(self):
        with temp_dir(prefix="pl-test-148f-t3-") as home:
            (Path(home) / ".claude").mkdir(parents=True, exist_ok=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["health", "--install-commands", "--home", home])
            self.assertEqual(code, 0)
            self.assertEqual(
                out.getvalue().splitlines(),
                ["pl-health.md: created", "pl-fix.md: created", "pl-config.md: created", "pl-drive.md: created"],
            )
            self.assertEqual(
                [name for name, _text in health.COMMAND_FILES],
                ["pl-health.md", "pl-fix.md", "pl-config.md", "pl-drive.md"],
            )
            help_out = io.StringIO()
            with contextlib.redirect_stdout(help_out):
                try:
                    cli.main(["health", "--help"])
                except SystemExit as exc:
                    self.assertEqual(exc.code, 0)
                else:
                    self.fail("expected SystemExit")
            self.assertIn("/pl-drive", help_out.getvalue())

    def test_t4_rules_version_11(self):
        self.assertEqual(rules.RULES_VERSION, 12)
        self.assertTrue(rules.render().startswith("<!-- packleader:rules begin v12 -->"))

    def test_t5_drive_rule_insert(self):
        lines = rules.render().splitlines()
        anchor = "  commit in one call); run `pl gate`, `pl verify` or `pl commit` alone only to redo a single step."
        i = lines.index(anchor)
        self.assertEqual(lines[i + 1], "- Drive every card with `pl drive next <batch_dir>`: run the command it prints (or do the work its `why:` line")
        self.assertEqual(lines[i + 2], "  names), then run it again, until it says `done` or `stopped`. Never skip, reorder or repeat a step yourself and")
        self.assertEqual(lines[i + 3], "  never wait for a go between steps; the owner stops a card with `pl drive stop <batch_dir>`.")
        self.assertEqual(lines[i + 4], "  Drive cards that do not depend on each other side by side, never one after another: start each long step in")
        self.assertEqual(lines[i + 5], "  the background and step the next card while it runs.")
        self.assertTrue(lines[i + 6].startswith("- Before you open or merge an MR"))
        for line in lines[i + 1 : i + 6]:
            self.assertLessEqual(len(line), 120)
        block = rules.render()
        self.assertEqual(block.count("pl drive next <batch_dir>"), 1)
        self.assertEqual(block.count("pl drive stop <batch_dir>"), 1)

    def test_t6_manual_names_pl_drive(self):
        path = Path(__file__).resolve().parent.parent / "docs" / "manual.md"
        with open(path, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        self.assertIn("/pl-drive audit/01-add-discount", text)
        self.assertIn("The rules block (v12) tells a session to drive every card this way", text)
        self.assertIn("/pl-drive audit/01-add-discount audit/02-fix-login` drives both side by side", text)
        self.assertIn("cards that do not depend on each other side by side", text)
        for line in text.splitlines():
            if line.startswith("| `pl health --install-commands`"):
                self.assertIn("/pl-drive", line)
                break
        else:
            self.fail("install-commands row missing")


if __name__ == "__main__":
    unittest.main()
