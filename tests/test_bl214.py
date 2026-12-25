"""No send-back while running work and an owner item are all that is left (BL-214)."""

import unittest
from unittest import mock

from packleader import nag, nag_model
from tests.test_bl149a import _fake_urlopen, _pack_gemini
from tests.test_bl204 import HEAD, WORK_HEAD, _Project, _owner, _say, _tool
from tests.test_nag import _block_payload, _nag_env

WAITS = "**Left (needs you):**\n- a yes for the two old branches\n\n**Ongoing:**\n- the build"
MINE = WAITS + "\n\n**Left (mine):**\n- the next item"
OWNERS = "May I delete the two old branches?\n\n" + WAITS
OWN = "Should I name the file alpha or beta?\n\n" + WAITS


def _run(case, records, message, p_ask, p_work, pending):
    p = _Project(case, pack=False)
    _pack_gemini(p.root)
    answers = {"self_ask": {"noul": p_ask}}
    answers.update({"work_left_%d" % n: {"noul": p_work} for n in (1, 2, 3)})
    with _nag_env(GEMINI_API_KEY="test-key"):
        with mock.patch.object(nag_model.urllib.request, "urlopen", _fake_urlopen({"answers": answers})):
            with mock.patch.object(nag, "_pending_tasks", return_value=pending):
                return p.stop(records, message)


class WaitingTest(unittest.TestCase):
    def test_bl214_t1_the_footer_that_waits(self):
        self.assertTrue(nag._waits_on_owner(WAITS))
        self.assertTrue(nag._waits_on_owner("Left (needs you): a yes\nOngoing: the build"))
        for text in (MINE, "Ongoing: the build", "Left (needs you): a yes", "Left: a yes\nOngoing: x"):
            self.assertFalse(nag._waits_on_owner(text), text)

    def test_bl214_t2_work_left_is_not_sent_back_while_it_waits(self):
        records = [_owner(), _say(WAITS)]
        self.assertEqual(_run(self, records, WAITS, 0.1, 0.9, 1), "")
        for message, pending in ((WAITS, 0), (MINE, 1)):
            out = _run(self, [_owner(), _say(message)], message, 0.1, 0.9, pending)
            self.assertTrue(_block_payload(out)["reason"].startswith(WORK_HEAD), message)

    def test_bl214_t3_an_owner_question_stands_and_another_is_sent_back(self):
        self.assertEqual(_run(self, [_owner(), _say(OWNERS)], OWNERS, 0.9, 0.9, 1), "")
        out = _run(self, [_owner(), _say(OWN)], OWN, 0.9, 0.9, 1)
        self.assertIn("asks the owner something", _block_payload(out)["reason"])

    def test_bl214_t4_a_session_that_worked_may_stop_while_it_waits(self):
        records = [_owner(), _tool(), _say(WAITS)]
        self.assertEqual(_run(self, records, WAITS, 0.1, 0.1, 1), "")
        out = _run(self, records, WAITS, 0.1, 0.1, 0)
        self.assertTrue(_block_payload(out)["reason"].startswith(HEAD))


if __name__ == "__main__":
    unittest.main()
