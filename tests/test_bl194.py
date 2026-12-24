"""The built-in question check sends back fewer replies that ask nothing it may decide (BL-194)."""

import unittest

from packleader import nag


class T1OwnerItemTest(unittest.TestCase):
    def test_bl194_t1_owner_item_in_a_numbered_question(self):
        merge = "1. May I merge #4 and #6 into `main`, in that order? #4 holds the other ready pull requests."
        other = "2. May I use the second settings folder for a test call?"
        text = "All green.\n\n" + merge + "\n" + other
        self.assertEqual(nag._open_question(text), "")
        self.assertEqual(nag._open_question(text, merge_ok=True), other)
        self.assertEqual(
            nag._open_question("All green.\n\n1. Which name? Both are free.\n2. Shall I go on?"),
            "2. Shall I go on?",
        )
        self.assertEqual(nag._open_question("All green.\n\n1. Which name? Both are free."), "")
        self.assertEqual(nag._open_question("All green.\n\n1. Which name? Let me know."), "")

    def test_bl194_t2_paid_call_or_key(self):
        for line in (
            "May I make a few paid test calls?",
            "May I use your Gemini key for this?",
            "May I use your API key for this?",
            "Which api-key shall I use?",
        ):
            with self.subTest(line=line):
                self.assertEqual(nag._open_question("Ready.\n\n" + line), "")
        for line in ("Is the keyboard layout fine?", "Shall I sort by the primary key?"):
            with self.subTest(line=line):
                self.assertEqual(nag._open_question("Ready.\n\n" + line), line)


class T3AskTest(unittest.TestCase):
    def test_bl194_t3_tell_me_and_decided(self):
        quiet = (
            "I sent the other session a request to run `pl health` and tell me whether it still warns. Its reply will settle it.",
            "Decided: the short name goes on the page, because it is public already. Tell me if you want another one.",
            "**Decided (today):** B, because it is cheaper. Let me know if not.",
        )
        for line in quiet:
            with self.subTest(line=line):
                self.assertEqual(nag._open_question("Fixed.\n\n" + line), "")
        asks = (
            "Tell me if you want the other one.",
            "Both work. Tell me whether B is fine.",
            "Both work, please tell me how to go on.",
            "Look at both and tell me which one you want.",
            "Decided: B, because it is cheaper. Is that fine?",
        )
        for line in asks:
            with self.subTest(line=line):
                self.assertEqual(nag._open_question("Fixed.\n\n" + line), line)


if __name__ == "__main__":
    unittest.main()
