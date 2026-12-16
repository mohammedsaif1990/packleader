"""Changelog section extraction for the GitHub release notes (BL-97, tests T2-T5)."""

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path

import packleader
from tests.support import temp_dir


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "changelog_section.py"

spec = importlib.util.spec_from_file_location("bl97_changelog_section", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
changelog_section = module


class ChangelogSectionTest(unittest.TestCase):
    def test_bl97_t2_current_version_has_section(self):
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        body = changelog_section.section(text, packleader.__version__)
        self.assertIsInstance(body, str)
        self.assertTrue(any(not ch.isspace() for ch in body))

    def test_bl97_t3_exact_version(self):
        text = "# Changelog\n\n## 0.0.21 (2026-12-15)\n\n- a\n\n## 0.0.2 (2026-12-07)\n\n- b\n- c\n"
        self.assertEqual(changelog_section.section(text, "0.0.2"), "- b\n- c")
        self.assertEqual(changelog_section.section(text, "v0.0.21"), "- a")
        self.assertIsNone(changelog_section.section(text, "0.0.3"))

    def test_bl97_t4_empty_section_and_no_date(self):
        text = "## 1.0.0\n\n## 0.9.0\r\n- x\r\n"
        self.assertIsNone(changelog_section.section(text, "1.0.0"))
        self.assertEqual(changelog_section.section(text, "0.9.0"), "- x")

    def test_bl97_t5_command_line(self):
        text = "# Changelog\n\n## 0.0.21 (2026-12-15)\n\n- a\n\n## 0.0.2 (2026-12-07)\n\n- b\n- c\n"
        with temp_dir() as tmp:
            changelog = os.path.join(tmp, "CHANGELOG.md")
            with open(changelog, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "v0.0.21", "--file", changelog],
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, b"- a\n")
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "0.0.3", "--file", changelog],
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, b"")
            self.assertIn(b"no section for 0.0.3", proc.stderr)
            missing = os.path.join(tmp, "does-not-exist.md")
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "0.0.3", "--file", missing],
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn(b"cannot read", proc.stderr)


if __name__ == "__main__":
    unittest.main()
