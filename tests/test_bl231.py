"""An owner item that stays listed is not sent back again after more work (BL-231)."""

import unittest

from tests.test_bl187 import Case, _owner, _reply, _told

ASKS = "asks the owner something"
ITEM = "\n\n**Left (needs you):**\n- the base of the master branches"
LISTED = "The checks are green." + ITEM + "\n\n**Done:**\n- the checks"
WORK = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash"}]}}


class ListedItemTest(Case):
    def after_a_send_back(self, reply):
        self.toml('[nag]\nmodel = "gemini"\n')
        first = "Which base should the master branches start from?" + ITEM
        return self.stop([_owner(), _reply(first), _told(), WORK, _reply(reply)], reply)

    def test_bl231_t1_a_listed_item_is_not_sent_back_again(self):
        self.assertNotIn(ASKS, self.after_a_send_back(LISTED))
        self.assertEqual(self.asked, 1)

    def test_bl231_t2_a_new_item_is_sent_back(self):
        reply = LISTED.replace("\n\n**Done:**", "\n- the colour of the new button\n\n**Done:**")
        self.assertIn(ASKS, self.after_a_send_back(reply))

    def test_bl231_t3_an_ask_in_the_text_is_sent_back(self):
        self.assertIn(ASKS, self.after_a_send_back("Your call on the button colour.\n\n" + LISTED))

    def test_bl231_t4_the_first_time_is_sent_back(self):
        self.toml('[nag]\nmodel = "gemini"\n')
        self.assertIn(ASKS, self.stop([_owner(), WORK, _reply(LISTED)], LISTED))

    def test_bl231_t5_an_early_ask_in_the_text_is_sent_back(self):
        reply = "Your call on the button colour.\n\nThe build passed.\nThe tests passed.\n\n" + LISTED
        self.assertIn(ASKS, self.after_a_send_back(reply))


if __name__ == "__main__":
    unittest.main()
