"""An item listed under Ongoing is not offered as the next one (BL-237)."""

import unittest
from unittest import mock

from packleader import nag
from tests.test_bl204 import HEAD, _Project, _owner, _say, _tool
from tests.test_nag import _block_payload, _nag_env

TWO = "- [ ] BL-7 alpha\n- [ ] BL-70 beta\n"
ONE = "- [ ] BL-7 alpha\n"
RUNS = "**Left (mine):**\n- the push\n\n**Ongoing:**\n- the finish step for BL-7\n\n**Done:**\n- the brief"


def _run(case, backlog, reply, pending=1, worked=True):
    p = _Project(case, backlog=backlog)
    records = [_owner(), _tool(), _say(reply)] if worked else [_owner(), _say(reply)]
    with _nag_env():
        with mock.patch.object(nag, "_pending_tasks", return_value=pending):
            out = p.stop(records, reply)
    return _block_payload(out)["reason"] if out else ""


class UnderWayTest(unittest.TestCase):
    def test_bl237_t1_the_running_item_is_not_offered(self):
        reason = _run(self, TWO, RUNS)
        self.assertIn("- BL-70 beta", reason)
        self.assertNotIn("- BL-7 alpha", reason)

    def test_bl237_t2_only_the_running_item_is_open(self):
        self.assertTrue(_run(self, ONE, RUNS).startswith(HEAD))

    def test_bl237_t3_nothing_runs(self):
        self.assertIn("- BL-7 alpha", _run(self, ONE, RUNS, pending=0))

    def test_bl237_t4_an_item_named_elsewhere_is_offered(self):
        reply = "**Ongoing:**\n- the build\n\nBL-7 comes after it.\n\n**Done:**\n- the brief for BL-7"
        self.assertIn("- BL-7 alpha", _run(self, ONE, reply))

    def test_bl237_t5_an_item_without_an_id_is_offered(self):
        self.assertIn("- alpha", _run(self, "- [ ] alpha\n", RUNS))

    def test_bl237_t6_words_only_turn_with_only_the_running_item(self):
        reply = "**Ongoing:**\n\n- the judges\n  on BL-7\n\n**Done:**\n- the brief"
        self.assertEqual(_run(self, ONE, reply, worked=False), "")


if __name__ == "__main__":
    unittest.main()
