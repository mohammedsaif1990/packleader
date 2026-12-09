"""Source-checkout hook registration tests for BL-44."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from tests.support import temp_dir


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _run_entry(home, status_mock):
    with mock.patch("pathlib.Path.home", return_value=home):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_NO_HOOK", None)
            with status_mock:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out):
                    with contextlib.redirect_stderr(err):
                        code = cli.entry(["rules", "show"])
    return code, out.getvalue(), err.getvalue()


class ReleaseTest(unittest.TestCase):
    def test_bl44_t1_release_registers_both_hooks(self):
        with temp_dir(prefix="pl-test-bl44-t1-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            code, _, _ = _run_entry(
                home,
                mock.patch.object(
                    cli.install_check, "status", return_value="release"
                ),
            )
            self.assertEqual(code, 0)
            settings = home / ".claude" / "settings.json"
            data = json.loads(_read_bytes(settings).decode("utf-8"))
            self.assertEqual(
                data["hooks"]["SessionStart"][0]["hooks"][0]["command"],
                "pl rules show",
            )
            self.assertEqual(
                data["hooks"]["Stop"][0]["hooks"][0],
                {
                    "type": "command",
                    "command": "pl nag || exit 0",
                    "timeout": 120,
                },
            )


class SourceTest(unittest.TestCase):
    def test_bl44_t2_source_registers_nothing(self):
        with temp_dir(prefix="pl-test-bl44-t2-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            code, _, err_text = _run_entry(
                home,
                mock.patch.object(
                    cli.install_check, "status", return_value="source"
                ),
            )
            self.assertEqual(code, 0)
            self.assertFalse(
                (home / ".claude" / "settings.json").exists()
            )
            self.assertNotIn("added a", err_text)


class EditableTest(unittest.TestCase):
    def test_bl44_t3_editable_registers_nothing(self):
        with temp_dir(prefix="pl-test-bl44-t3-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            code, _, err_text = _run_entry(
                home,
                mock.patch.object(
                    cli.install_check, "status", return_value="editable"
                ),
            )
            self.assertEqual(code, 0)
            self.assertFalse(
                (home / ".claude" / "settings.json").exists()
            )
            self.assertNotIn("added a", err_text)


class StatusErrorTest(unittest.TestCase):
    def test_bl44_t4_status_error_registers_nothing(self):
        with temp_dir(prefix="pl-test-bl44-t4-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            code, _, _ = _run_entry(
                home,
                mock.patch.object(
                    cli.install_check,
                    "status",
                    side_effect=RuntimeError("x"),
                ),
            )
            self.assertEqual(code, 0)
            self.assertFalse(
                (home / ".claude" / "settings.json").exists()
            )


if __name__ == "__main__":
    unittest.main()
