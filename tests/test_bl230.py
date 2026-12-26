"""The send-back says what the model's score means (BL-230)."""

import unittest
from unittest import mock

from packleader import nag, nag_model


class ScoreWordsTest(unittest.TestCase):
    def test_bl230_t1_the_work_send_back_gives_the_score_and_the_bar(self):
        with mock.patch.object(nag_model, "WORK_THRESHOLD", 0.3):
            line = nag._work_reason(0.73).split("\n")[0]
        self.assertEqual(
            line,
            "Packleader: your reply leaves work you can do now (gemini-decision-2 scores this 0.73 on 0 to 1;"
            " 0.30 or more sends a reply back). Do it now.",
        )

    def test_bl230_t2_the_question_send_back_gives_the_score_and_the_bar(self):
        with mock.patch.object(nag_model, "THRESHOLD", 0.6):
            line = nag._model_reason(0.9).split("\n")[0]
        self.assertEqual(
            line,
            "Packleader: your reply asks the owner something you can decide yourself (gemini-decision-2 scores this"
            " 0.90 on 0 to 1; 0.60 or more sends a reply back).",
        )


if __name__ == "__main__":
    unittest.main()
