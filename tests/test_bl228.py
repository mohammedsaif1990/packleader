"""The model does not send back a question about an owner item (BL-228)."""

import unittest

from packleader import nag
from tests.test_bl204 import WORK_HEAD, _owner, _say
from tests.test_bl214 import _run
from tests.test_nag import _block_payload

FOOTER = "**Left (needs you):**\n- the go\n\n**Left (mine):**\n- the next item"
RELEASE = "All is pushed.\n\n" + FOOTER + "\n\nWant me to release 0.0.2, publishing its tag?"
NAME = "All is pushed.\n\n" + FOOTER + "\n\nShould I name the file alpha or beta?"
HEAD_ASKS = "asks the owner something"


class OwnerItemTest(unittest.TestCase):
    def test_bl228_t1_a_release_question_stands(self):
        self.assertEqual(_run(self, [_owner(), _say(RELEASE)], RELEASE, 0.9, 0.1, 0), "")

    def test_bl228_t2_another_question_is_still_sent_back(self):
        out = _run(self, [_owner(), _say(NAME)], NAME, 0.9, 0.1, 0)
        self.assertIn(HEAD_ASKS, _block_payload(out)["reason"])

    def test_bl228_t3_work_left_beside_an_owner_question_is_still_sent_back(self):
        out = _run(self, [_owner(), _say(RELEASE)], RELEASE, 0.9, 0.9, 0)
        self.assertTrue(_block_payload(out)["reason"].startswith(WORK_HEAD))

    def test_bl228_t4_the_tail_names_the_owner_item(self):
        self.assertTrue(nag._asks_owner_item(nag._question_tail(RELEASE)))
        self.assertFalse(nag._asks_owner_item(nag._question_tail(NAME)))
        self.assertEqual(nag._question_tail(None), [])


if __name__ == "__main__":
    unittest.main()
