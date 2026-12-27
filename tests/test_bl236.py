"""No reminder while work runs and nothing can be started (BL-236)."""

import unittest
from unittest import mock

from packleader import nag, nag_model
from tests.test_bl149a import _fake_urlopen, _pack_gemini
from tests.test_bl204 import HEAD, WORK_HEAD, _Project, _owner, _sent_back, _say, _tool
from tests.test_nag import _block_payload, _nag_env

MINE = "**Left (mine):**\n- review the round\n\n**Ongoing:**\n- the build\n\n**Done:**\n- the draft"
NOTHING = "Nothing else can start until the build finishes.\n\n" + MINE


def _run(p, records, message, p_work, pending):
    answers = {"self_ask": {"noul": 0.01}}
    answers.update({"work_left_%d" % n: {"noul": p_work} for n in (1, 2, 3)})
    with _nag_env(GEMINI_API_KEY="test-key"):
        with mock.patch.object(nag_model.urllib.request, "urlopen", _fake_urlopen({"answers": answers})):
            with mock.patch.object(nag, "_pending_tasks", return_value=pending):
                return p.stop(records, message)


def _built_in(p, records, message, pending):
    with _nag_env():
        with mock.patch.object(nag, "_pending_tasks", return_value=pending):
            return p.stop(records, message)


class WaitingReminderTest(unittest.TestCase):
    def project(self, backlog=None):
        p = _Project(self, backlog=backlog, pack=False)
        _pack_gemini(p.root)
        return p

    def test_bl236_t1_no_reminder_while_work_runs_and_nothing_can_start(self):
        self.assertEqual(_run(self.project(), [_owner(), _tool(), _say(MINE)], MINE, 0.05, 1), "")

    def test_bl236_t2_the_reminder_stands_when_nothing_runs(self):
        out = _run(self.project(), [_owner(), _tool(), _say(MINE)], MINE, 0.05, 0)
        self.assertTrue(_block_payload(out)["reason"].startswith(HEAD))

    def test_bl236_t3_the_open_item_reminder_goes_out_twice_at_most(self):
        p = self.project(backlog="- [ ] alpha\n")
        records = [_owner(), _tool(), _say(MINE)]
        sent = []
        for _ in range(4):
            sent.append(_run(p, records, MINE, 0.05, 1))
            records += [_sent_back(), _tool(), _say(MINE)]
        self.assertEqual([out != "" for out in sent], [True, True, False, False])
        for out in sent[:2]:
            reason = _block_payload(out)["reason"]
            self.assertIn("- alpha", reason)
            self.assertNotIn(HEAD, reason)

    def test_bl236_t4_work_the_model_reads_is_still_sent_back(self):
        out = _run(self.project(), [_owner(), _tool(), _say(MINE)], MINE, 0.9, 1)
        self.assertTrue(_block_payload(out)["reason"].startswith(WORK_HEAD))

    def test_bl236_t5_the_words_that_nothing_else_can_start(self):
        p = _Project(self)
        self.assertEqual(_built_in(p, [_owner(), _tool(), _say(NOTHING)], NOTHING, 1), "")

    def test_bl236_t6_the_words_count_only_while_work_runs(self):
        p = _Project(self)
        out = _built_in(p, [_owner(), _tool(), _say(NOTHING)], NOTHING, 0)
        self.assertTrue(_block_payload(out)["reason"].startswith(HEAD))


if __name__ == "__main__":
    unittest.main()
