"""Rules check versions, hook line and non-product folder (BL-157)."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import rules
from tests.support import temp_dir


def _hook(home):
    claude_dir = Path(home) / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    with open(claude_dir / "settings.json", "w", encoding="utf-8", newline="") as handle:
        json.dump({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "pl rules show"}]}]}}, handle)


def _check(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return (code, out.getvalue(), err.getvalue())


def _v8_block():
    return rules.render().replace(rules.BEGIN, "<!-- packleader:rules begin v8 -->")


class RulesCheckVersionsTest(unittest.TestCase):
    def test_bl157_t1_not_a_product_folder(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            with temp_dir(prefix="pl-test-bl157-t1-") as tmp:
                with temp_dir(prefix="pl-test-bl157-t1-home-") as home:
                    with mock.patch("pathlib.Path.home", return_value=Path(home)):
                        _hook(home)
                        code, out, err = _check(["rules", "check", "--root", tmp])
                        self.assertEqual(code, 0)
                        self.assertIn(
                            "not a product folder: " + tmp + " has no .packleader, so no CLAUDE.md is needed here",
                            out,
                        )
                        self.assertIn(
                            "hook: the SessionStart hook (pl rules show) delivers the rules to every session",
                            out,
                        )
                        self.assertNotIn("run pl rules install", out)
                        self.assertNotIn("run pl rules install", err)
                        os.remove(Path(home) / ".claude" / "settings.json")
                        code, out, err = _check(["rules", "check", "--root", tmp])
                        self.assertEqual(code, 1)
                        self.assertIn(
                            "hook: no SessionStart hook runs pl rules show; sessions get the rules only from CLAUDE.md",
                            out,
                        )

    def test_bl157_t2_outdated_v8_then_install(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            with temp_dir(prefix="pl-test-bl157-t2-") as tmp:
                with temp_dir(prefix="pl-test-bl157-t2-home-") as home:
                    with mock.patch("pathlib.Path.home", return_value=Path(home)):
                        (Path(tmp) / ".packleader").mkdir()
                        (Path(tmp) / "CLAUDE.md").write_text(_v8_block() + "\n", encoding="utf-8")
                        code, out, err = _check(["rules", "check", "--root", tmp])
                        self.assertEqual(code, 1)
                        self.assertIn("(v8, current v12; run pl rules install)", err)
                        install_code = cli.main(["rules", "install", "--root", tmp])
                        self.assertEqual(install_code, 0)
                        code, out, err = _check(["rules", "check", "--root", tmp])
                        self.assertEqual(code, 0)
                        self.assertIn("(v12)", out)

    def test_bl157_t3_same_version_other_text(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            with temp_dir(prefix="pl-test-bl157-t3-") as tmp:
                with temp_dir(prefix="pl-test-bl157-t3-home-") as home:
                    with mock.patch("pathlib.Path.home", return_value=Path(home)):
                        (Path(tmp) / ".packleader").mkdir()
                        (Path(tmp) / "CLAUDE.md").write_text(
                            rules.render("A.md", "B.md") + "\n", encoding="utf-8"
                        )
                        code, out, err = _check(["rules", "check", "--root", tmp])
                        self.assertEqual(code, 1)
                        self.assertIn("(v12, current v12, other text; run pl rules install)", err)

    def test_bl157_t4_missing_in_product_folder_and_user(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            with temp_dir(prefix="pl-test-bl157-t4-") as tmp:
                with temp_dir(prefix="pl-test-bl157-t4-home-") as home:
                    with mock.patch("pathlib.Path.home", return_value=Path(home)):
                        _hook(home)
                        (Path(tmp) / ".packleader").mkdir()
                        code, out, err = _check(["rules", "check", "--root", tmp])
                        self.assertEqual(code, 1)
                        self.assertIn("missing: ", err)
                        self.assertIn("run pl rules install", err)
                        self.assertIn(
                            "hook: the SessionStart hook (pl rules show) delivers the rules to every session",
                            out,
                        )
                        code, out, err = _check(["rules", "check", "--user"])
                        self.assertEqual(code, 1)
                        self.assertIn("missing: ", err)

    def test_bl157_t5_found_version_and_hook(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            with temp_dir(prefix="pl-test-bl157-t5-") as tmp:
                with temp_dir(prefix="pl-test-bl157-t5-home-") as home:
                    with mock.patch("pathlib.Path.home", return_value=Path(home)):
                        v8_path = Path(tmp) / "v8.md"
                        v8_path.write_text(_v8_block() + "\n", encoding="utf-8")
                        self.assertEqual(rules.found_version(v8_path), 8)
                        self.assertIsNone(rules.found_version(Path(tmp) / "does-not-exist.md"))
                        plain_path = Path(tmp) / "plain.md"
                        plain_path.write_text("hello\n", encoding="utf-8")
                        self.assertIsNone(rules.found_version(plain_path))
                        raw_path = Path(tmp) / "raw.md"
                        with open(raw_path, "wb") as handle:
                            handle.write(b"\xff\xfe\x00")
                        self.assertIsNone(rules.found_version(raw_path))
                        self.assertFalse(rules.session_hook_present(home))
                        settings = Path(home) / ".claude" / "settings.json"
                        settings.parent.mkdir(parents=True, exist_ok=True)
                        with open(settings, "w", encoding="utf-8", newline="") as handle:
                            handle.write("not json")
                        self.assertFalse(rules.session_hook_present(home))
                        _hook(home)
                        self.assertTrue(rules.session_hook_present(home))


if __name__ == "__main__":
    unittest.main()
