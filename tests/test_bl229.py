"""A process without GEMINI_API_KEY reads the user's Windows variable (BL-229)."""

import contextlib
import os
import unittest
from unittest import mock

from packleader import health, nag_model
from tests.support import temp_dir


@contextlib.contextmanager
def _environment(**env):
    with mock.patch.dict(os.environ, env):
        for name in (nag_model.KEY_ENV, nag_model.MODEL_ENV):
            if name not in env:
                os.environ.pop(name, None)
        yield


def _user(value):
    return mock.patch.object(nag_model, "_user_variable", return_value=value)


class UserVariableTest(unittest.TestCase):
    def test_bl229_t1_the_user_variable_stands_in_for_a_missing_one(self):
        with temp_dir(prefix="pl-test-bl229-t1-") as tmp:
            with _environment(PACKLEADER_NAG_MODEL="gemini"), _user("from-user"):
                self.assertEqual(nag_model.api_key(), "from-user")
                self.assertIsNone(nag_model.missing_key_note(tmp))
                found, ok = [], []
                health._check_nag_model(tmp, found, ok)
                self.assertEqual((found, ok), ([], ["nag-model-key"]))

    def test_bl229_t2_the_process_variable_wins(self):
        with _environment(GEMINI_API_KEY="from-process"), _user("from-user"):
            self.assertEqual(nag_model.api_key(), "from-process")
        with _environment(GEMINI_API_KEY="   "), _user("from-user"):
            self.assertEqual(nag_model.api_key(), "from-user")

    @unittest.skipUnless(os.name == "nt", "the registry is Windows only")
    def test_bl229_t3_only_text_is_taken_from_the_registry(self):
        with mock.patch("winreg.OpenKey"), mock.patch("winreg.QueryValueEx", return_value=(" k ", 1)):
            self.assertEqual(nag_model._user_variable(nag_model.KEY_ENV), "k")
        with mock.patch("winreg.OpenKey"), mock.patch("winreg.QueryValueEx", return_value=(7, 4)):
            self.assertEqual(nag_model._user_variable(nag_model.KEY_ENV), "")
        with mock.patch("winreg.OpenKey", side_effect=OSError("no such key")):
            self.assertEqual(nag_model._user_variable(nag_model.KEY_ENV), "")

    def test_bl229_t4_with_neither_the_reason_stays_no_key(self):
        with temp_dir(prefix="pl-test-bl229-t4-") as tmp:
            with _environment(PACKLEADER_NAG_MODEL="gemini"), _user(""):
                detail = {}
                self.assertIsNone(nag_model.ask("Shall I go on?", tmp, detail=detail))
                self.assertEqual(detail["reason"], "no_key")


if __name__ == "__main__":
    unittest.main()
