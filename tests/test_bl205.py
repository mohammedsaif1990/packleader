"""The footer is titled bullet lists, with what needs the owner first (BL-205)."""

import os
import unittest

from packleader import blocks, nag, rules
from tests.support import temp_dir
from tests.test_bl148c import _stop
from tests.test_nag import _block_payload, _nag_env, _write

FOOTER = (
    "**Left (needs you):**\n- approve the release\n\n"
    "**Left (mine):**\n- read the result\n\n"
    "**Done:**\n- pushed\n\n"
    "**Decided:**\n- threshold 0.5, because both pass"
)


class FooterTest(unittest.TestCase):
    def test_bl205_t1_one_block_is_a_footer(self):
        for text in ("**Left (mine):**\n- x", "**Ongoing:**\n- x", "### Done:\n- x", FOOTER):
            with self.subTest(text):
                self.assertEqual(nag.footer_gap(text), [])
        self.assertEqual(nag.footer_gap("**Decided:**\n- x"), ["Done", "Left"])

    def test_bl205_t2_rules_name_the_blocks_in_order(self):
        block = rules.render()
        places = [block.index("**%s:**" % name) for name in
                  ("Left (needs you)", "Left (mine)", "Ongoing", "Done", "Decided")]
        self.assertEqual(places, sorted(places))

    def test_bl205_t3_items_under_a_footer_title_are_not_read_as_asks(self):
        self.assertEqual(
            nag._open_question("Which one do you want?\n\n" + FOOTER),
            "Which one do you want?",
        )
        self.assertEqual(nag._open_question("All is pushed.\n\n**Left (needs you):**\n- which name?"), "")
        self.assertEqual(nag._open_question(FOOTER + "\n\nWhich one do you want?"), "Which one do you want?")

    def test_bl205_t4_a_hand_off_is_read_in_the_left_blocks_only(self):
        left = "**Left (mine):**\n- tell me when the memory is free"
        self.assertEqual(blocks.handoff(left), ("memory", "- tell me when the memory is free"))
        done = "**Left (mine):**\n- go on\n\n**Done:**\n- asked you to tell me when the memory is free"
        self.assertEqual(blocks.handoff(done), ("", ""))
        decided = "**Left (mine):**\n- go on\n\n**Decided:**\n- no more: tell me when the memory is free"
        self.assertEqual(blocks.handoff(decided), ("", ""))

    def test_bl205_t5_the_send_back_names_the_shape(self):
        with temp_dir(prefix="pl-test-bl205-") as tmp:
            with temp_dir(prefix="pl-test-bl205home-") as home:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [x] done\n")
                with _nag_env(PACKLEADER_NO_FOOTER=""):
                    reason = _block_payload(_stop(tmp, home, "All done."))["reason"]
        self.assertIn("titled bullet lists", reason)
        self.assertIn("**Left (needs you):**", reason)


if __name__ == "__main__":
    unittest.main()
