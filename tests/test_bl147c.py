"""`/pl-config` slash command installed by `pl health --install-commands` (BL-147c)."""

import contextlib
import io
import unittest
from pathlib import Path

from packleader import cli, health
from tests.support import temp_dir
from tests.test_config import MINIMAL_TOML, _write_pack


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class Bl147cTest(unittest.TestCase):
    def test_t1_install_commands_writes_pl_config(self):
        with temp_dir(prefix="pl-test-147c-t1-") as home:
            (Path(home) / ".claude").mkdir(parents=True, exist_ok=True)
            result = health.install_commands(home)
            self.assertEqual(result.get("pl-config.md"), "created")
            target = Path(home) / ".claude" / "commands" / "pl-config.md"
            self.assertEqual(target.read_text(encoding="utf-8"), health.CONFIG_COMMAND_TEXT)
            text = health.CONFIG_COMMAND_TEXT
            self.assertTrue(text.startswith("---\ndescription:"))
            self.assertIn("argument-hint:", text)
            self.assertIn("pl config show --root .", text)
            self.assertIn("pl config get $ARGUMENTS --root .", text)
            self.assertIn("pl config set $ARGUMENTS --root .", text)
            self.assertIn("shell metacharacter", text)
            result = health.install_commands(home)
            self.assertEqual(result.get("pl-config.md"), "unchanged")
            target.write_text("old", encoding="utf-8", newline="\n")
            result = health.install_commands(home)
            self.assertEqual(result.get("pl-config.md"), "updated")
            self.assertEqual(target.read_text(encoding="utf-8"), health.CONFIG_COMMAND_TEXT)

    def test_t2_cli_prints_three_lines(self):
        with temp_dir(prefix="pl-test-147c-t2-") as home:
            (Path(home) / ".claude").mkdir(parents=True, exist_ok=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["health", "--install-commands", "--home", home])
            self.assertEqual(code, 0)
            self.assertEqual(
                out.getvalue().splitlines(),
                ["pl-health.md: created", "pl-fix.md: created", "pl-config.md: created", "pl-drive.md: created"],
            )

    def test_t3_text_ascii_and_command_files(self):
        self.assertTrue(health.CONFIG_COMMAND_TEXT.isascii())
        for line in health.CONFIG_COMMAND_TEXT.splitlines(keepends=True):
            self.assertTrue(line.endswith("\n"))
        self.assertEqual(
            [name for name, _text in health.COMMAND_FILES],
            ["pl-health.md", "pl-fix.md", "pl-config.md", "pl-drive.md"],
        )

    def test_t4_config_commands_parse(self):
        with temp_dir(prefix="pl-test-147c-t4-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, _, _ = _run(["config", "show", "--root", tmp])
            self.assertEqual(code, 0)
            code, _, _ = _run(["config", "get", "judge.max_items", "--root", tmp])
            self.assertEqual(code, 0)
            code, _, _ = _run(["config", "set", "judge.max_items", "--unset", "--root", tmp])
            self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
