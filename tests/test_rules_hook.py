"""SessionStart hook registration tests for BL-33 (Do 4)."""

import contextlib
import io
import json
import os
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import rules
from tests.support import temp_dir


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


class NoClaudeDirTest(unittest.TestCase):
    def test_bl33_t1_no_claude_dir_skipped(self):
        with temp_dir(prefix="pl-test-hook-t1-") as tmp:
            home = Path(tmp)
            with mock.patch("pathlib.Path.home", return_value=home):
                self.assertEqual(rules.ensure_hook(), "skipped")
                self.assertFalse((home / ".claude").exists())


class MissingFileTest(unittest.TestCase):
    def test_bl33_t2_missing_file_added_then_present(self):
        with temp_dir(prefix="pl-test-hook-t2-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                self.assertEqual(rules.ensure_hook(), "added")
                settings = home / ".claude" / "settings.json"
                raw = _read_bytes(settings)
                self.assertTrue(raw.endswith(b"\n"))
                self.assertEqual(
                    json.loads(raw.decode("utf-8")),
                    {
                        "hooks": {
                            "SessionStart": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "pl rules show",
                                        }
                                    ]
                                }
                            ]
                        }
                    },
                )
                self.assertEqual(rules.ensure_hook(), "present")
                self.assertEqual(_read_bytes(settings), raw)


class ExistingSettingsTest(unittest.TestCase):
    def test_bl33_t3_existing_settings_kept(self):
        with temp_dir(prefix="pl-test-hook-t3-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            settings = home / ".claude" / "settings.json"
            with open(settings, "w", encoding="utf-8", newline="") as handle:
                handle.write(
                    json.dumps(
                        {
                            "model": "x",
                            "hooks": {
                                "SessionStart": [
                                    {
                                        "hooks": [
                                            {
                                                "type": "command",
                                                "command": "echo hi",
                                            }
                                        ]
                                    }
                                ],
                                "Stop": [],
                            },
                        },
                        indent=2,
                    )
                    + "\n"
                )
            with mock.patch("pathlib.Path.home", return_value=home):
                self.assertEqual(rules.ensure_hook(), "added")
                data = json.loads(_read_bytes(settings).decode("utf-8"))
                self.assertEqual(data["model"], "x")
                self.assertEqual(data["hooks"]["Stop"], [])
                starts = data["hooks"]["SessionStart"]
                self.assertEqual(len(starts), 2)
                self.assertEqual(
                    starts[0]["hooks"][0]["command"], "echo hi"
                )
                self.assertEqual(
                    starts[1],
                    {
                        "hooks": [
                            {"type": "command", "command": "pl rules show"}
                        ]
                    },
                )


class BadSettingsTest(unittest.TestCase):
    def test_bl33_t4_bad_settings_skipped(self):
        with temp_dir(prefix="pl-test-hook-t4-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            settings = home / ".claude" / "settings.json"
            with mock.patch("pathlib.Path.home", return_value=home):
                with open(settings, "w", encoding="utf-8", newline="") as handle:
                    handle.write("{oops")
                before = _read_bytes(settings)
                self.assertEqual(rules.ensure_hook(), "skipped")
                self.assertEqual(_read_bytes(settings), before)
                with open(settings, "w", encoding="utf-8", newline="") as handle:
                    handle.write(json.dumps({"hooks": []}) + "\n")
                before = _read_bytes(settings)
                self.assertEqual(rules.ensure_hook(), "skipped")
                self.assertEqual(_read_bytes(settings), before)


class EntrySideEffectTest(unittest.TestCase):
    def test_bl33_t5_entry_registers_hook_main_has_no_side_effect(self):
        with temp_dir(prefix="pl-test-hook-t5-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                with mock.patch.object(cli.install_check, "status", return_value="release"):
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = cli.entry(["rules", "show"])
                self.assertEqual(code, 0)
                settings = home / ".claude" / "settings.json"
                self.assertTrue(settings.is_file())
                data = json.loads(_read_bytes(settings).decode("utf-8"))
                self.assertEqual(
                    data["hooks"]["SessionStart"][0]["hooks"][0]["command"],
                    "pl rules show",
                )
                self.assertIn("added a SessionStart hook", err.getvalue())
        with temp_dir(prefix="pl-test-hook-t5b-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                with mock.patch.dict(os.environ, {"PACKLEADER_NO_HOOK": "1"}):
                    with mock.patch.object(cli.install_check, "status", return_value="release"):
                        out, err = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = cli.entry(["rules", "show"])
                        self.assertEqual(code, 0)
                self.assertFalse(
                    (home / ".claude" / "settings.json").exists()
                )
        with temp_dir(prefix="pl-test-hook-t5c-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["rules", "show"])
                self.assertEqual(code, 0)
                self.assertFalse(
                    (home / ".claude" / "settings.json").exists()
                )


class RulesV2Test(unittest.TestCase):
    def test_bl33_t6_rules_v2_and_entry_points(self):
        with temp_dir(prefix="pl-test-hook-t6-") as tmp:
            with mock.patch(
                "pathlib.Path.home", return_value=Path(tmp)
            ):
                block = rules.render()
                self.assertIn("Never upgrade", block)
                self.assertTrue(
                    block.startswith(
                        "<!-- packleader:rules begin v11 -->"
                    )
                )
                path = (
                    Path(__file__).resolve().parent.parent / "pyproject.toml"
                )
                with open(path, "rb") as handle:
                    data = tomllib.load(handle)
                self.assertEqual(
                    data["project"]["scripts"]["pl"],
                    "packleader.cli:entry",
                )
                self.assertEqual(
                    data["project"]["scripts"]["packleader"],
                    "packleader.cli:entry",
                )
                main_path = (
                    Path(__file__).resolve().parent.parent
                    / "packleader"
                    / "__main__.py"
                )
                self.assertIn(
                    "entry()",
                    main_path.read_text(encoding="utf-8"),
                )


if __name__ == "__main__":
    unittest.main()
