"""Owner-only asks in the nag model question (BL-170)."""

import unittest

from packleader import nag_model


class OwnerOnlyTest(unittest.TestCase):
    def setUp(self):
        start = nag_model.QUESTION.index("Owner-only asks are: ") + len("Owner-only asks are: ")
        end = nag_model.QUESTION.index(". Answer yes only if ")
        self.asks = nag_model.QUESTION[start:end].split("; ")

    def test_t1_facts_of_the_reader_are_owner_only(self):
        self.assertIn(
            "a fact or business decision only the reader has, "
            "such as who the customers are, what to sell, prices, "
            "store or bank account data, contact addresses or "
            "what a word means in the reader's business",
            self.asks,
        )

    def test_t2_an_app_on_a_device_is_owner_only(self):
        self.assertIn(
            "installing, downloading or upgrading a tool, "
            "or installing an app on a device",
            self.asks,
        )

    def test_t3_the_other_owner_only_asks_stay(self):
        for entry in (
            "a git push, merge, release, tag, deploy or publish",
            "deleting or overwriting data",
            "spending money or choosing a paid plan",
            "a password, key, one-time code, login or access",
            "changing global settings, config files or the writer's own rules",
            "sending data to an outside service or deciding which projects may",
            "anything about another project or another session",
            "a command or physical action only the reader can do",
        ):
            with self.subTest(entry=entry):
                self.assertIn(entry, self.asks)


if __name__ == "__main__":
    unittest.main()
