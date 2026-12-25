"""BL-208: a question refused once is shown when asked again, as the refusal says."""

import json
import unittest

from packleader import guard_ask
from tests.support import temp_dir
from tests.test_bl116 import _ask, _env, _payload, _project, _reason_of, _run, _state


class AskedAgainTest(unittest.TestCase):
    def setUp(self):
        env = _env()
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        tmp = temp_dir(prefix="pl-test-bl208-")
        home = temp_dir(prefix="pl-test-bl208home-")
        self.tmp = tmp.__enter__()
        self.home = home.__enter__()
        self.addCleanup(tmp.__exit__, None, None, None)
        self.addCleanup(home.__exit__, None, None, None)
        _project(self.tmp)

    def ask(self, question, now):
        return _run(_payload(self.tmp, question), self.home, now=now)

    def test_bl208_t1_shown_long_after_the_refusal(self):
        _reason_of(self.ask("May I?", 1000.0))
        self.assertEqual(self.ask("May I?", 90000.0), "")

    def test_bl208_t2_shown_after_another_refusal_and_a_later_one(self):
        _reason_of(self.ask("First?", 1000.0))
        _reason_of(self.ask("Second?", 2000.0))
        self.assertEqual(self.ask("First?", 2010.0), "")

    def test_bl208_t3_one_of_two_refused_questions_asked_alone(self):
        _reason_of(_run(_ask(self.tmp, ["A way?", "B way?"]), self.home, now=1000.0))
        self.assertEqual(self.ask("B way?", 5000.0), "")

    def test_bl208_t4_a_new_question_is_still_refused(self):
        _reason_of(self.ask("First?", 1000.0))
        _reason_of(self.ask("Never asked?", 5000.0))
        _reason_of(_run(_ask(self.tmp, ["First?", "Another?"]), self.home, now=9000.0))

    def test_bl208_t5_the_kept_list_is_bounded(self):
        for i in range(guard_ask.ASK_KEPT + 5):
            _reason_of(self.ask("Q%d?" % i, 1000.0 * (i + 1)))
        found = json.loads(_state(self.home).read_text(encoding="utf-8"))
        self.assertEqual(len(found["keys"]), guard_ask.ASK_KEPT)


if __name__ == "__main__":
    unittest.main()
