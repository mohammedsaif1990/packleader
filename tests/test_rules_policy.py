"""Rules policy bullet tests for BL-73c (Do 3)."""

import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import rules
from tests.support import temp_dir

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


class Bl73cRulesPolicyTest(unittest.TestCase):
    def test_bl73c_t1_block_v6_has_policy_bullet(self):
        block = rules.render()
        self.assertEqual(rules.RULES_VERSION, 10)
        self.assertTrue(
            block.startswith("<!-- packleader:rules begin v10 -->")
        )
        first = "- Before you open or merge an MR, run `pl policy show` and follow its `action:` line: with auto-merge on, a clean"
        second = "  round is merged without asking the owner and you report afterwards; every `stop_for` item still needs the"
        third = "  owner. With auto-merge off, ask the owner first."
        lines = block.split("\n")
        self.assertIn(first, lines)
        self.assertIn(second, lines)
        self.assertIn(third, lines)
        first_index = lines.index(first)
        redo_index = next(
            i for i, line in enumerate(lines) if "redo a single step" in line
        )
        keep_index = next(
            i for i, line in enumerate(lines) if line.startswith("- Keep tokens low")
        )
        self.assertGreater(first_index, redo_index)
        self.assertLess(first_index, keep_index)

    def test_bl73c_t2_install_replaces_v5_block(self):
        with temp_dir(prefix="pl-test-rules-t73c-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(
                    "<!-- packleader:rules begin v5 -->\nold\n<!-- packleader:rules end -->\n"
                )
            word = rules.install(path, rules.render())
            self.assertEqual(word, "updated")
            with open(path, "r", encoding="utf-8", newline="") as handle:
                text = handle.read()
            self.assertEqual(text.count("begin v10"), 1)
            self.assertNotIn("begin v5", text)
            self.assertNotIn("old", text.splitlines())


if __name__ == "__main__":
    unittest.main()
