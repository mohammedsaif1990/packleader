"""BL-213, BL-216, BL-217: three messages that left their reader without the way on."""

import os
import unittest
from unittest import mock

from packleader import nag_model, upgrade, worktree
from tests.support import temp_dir


class PathMessageTest(unittest.TestCase):
    def test_bl213_t1_the_message_names_the_key(self):
        text = worktree._PATH_NEEDED % ("app", "box", "app")
        self.assertEqual(
            text,
            "member app needs an absolute path on host box: set [members.app] path to one (~ is not expanded)",
        )


class MissingKeyTest(unittest.TestCase):
    def note(self, **env):
        with temp_dir(prefix="pl-test-bl216-") as tmp:
            with mock.patch.dict(os.environ, env):
                for name in (nag_model.KEY_ENV, nag_model.MODEL_ENV):
                    if name not in env:
                        os.environ.pop(name, None)
                return nag_model.missing_key_note(tmp)

    def test_bl216_t2_switched_on_without_a_key_says_so(self):
        note = self.note(**{nag_model.MODEL_ENV: "gemini"})
        self.assertIn("has no GEMINI_API_KEY", note)

    def test_bl216_t3_with_a_key_or_switched_off_says_nothing(self):
        self.assertIsNone(self.note(**{nag_model.MODEL_ENV: "gemini", nag_model.KEY_ENV: "k"}))
        self.assertIsNone(self.note())


class RepairedTest(unittest.TestCase):
    def test_bl217_t4_the_version_the_log_was_after_is_installed(self):
        command = upgrade.recover_command("packleader", "0.0.30")
        self.assertTrue(upgrade.repaired(command, "0.0.30"))
        self.assertTrue(upgrade.repaired(command, "0.0.31"))

    def test_bl217_t5_an_older_or_unknown_version_is_not_repaired(self):
        command = upgrade.recover_command("packleader", "0.0.30")
        self.assertFalse(upgrade.repaired(command, "0.0.29"))
        self.assertFalse(upgrade.repaired(command, "unknown"))
        self.assertFalse(upgrade.repaired("pl upgrade install", "0.0.30"))
        self.assertFalse(upgrade.repaired(None, "0.0.30"))


if __name__ == "__main__":
    unittest.main()
