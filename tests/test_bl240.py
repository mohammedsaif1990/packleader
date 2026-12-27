"""Small output faults from field notes (BL-240)."""

import io
import os
import sys
import unittest
from unittest import mock

from packleader import cli, nag
from tests.test_bl204 import HEAD, _Project, _owner, _say, _tool
from tests.test_nag import _block_payload, _nag_env


def _stop(p, message, pending, **env):
    with _nag_env(**env):
        with mock.patch.object(nag, "_pending_tasks", return_value=pending):
            return p.stop([_owner(), _tool(), _say(message)], message)


class LineBufferTest(unittest.TestCase):
    def test_bl240_t1_a_printed_line_reaches_a_file_at_once(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        seen = []

        def fake_main(argv=None):
            print("job=j-1 gate=test")
            seen.append(raw.getvalue())
            return 0

        with mock.patch.dict(os.environ, {"PACKLEADER_NO_HOOK": "1"}):
            with mock.patch.object(cli, "main", fake_main), mock.patch.object(sys, "stdout", out):
                cli.entry([])
        self.assertIn(b"job=j-1 gate=test", seen[0])


class StopHookTest(unittest.TestCase):
    def test_bl240_t2_the_footer_send_back_allows_the_line_asked_for(self):
        out = _stop(_Project(self), "The draft is written.", 0, PACKLEADER_NO_FOOTER="")
        self.assertIn("nothing above it but a line asked for here", _block_payload(out)["reason"])

    def test_bl240_t3_a_reply_without_a_word_stands_while_work_runs(self):
        self.assertEqual(_stop(_Project(self), "-", 1), "")

    def test_bl240_t4_a_reply_without_a_word_is_still_checked_when_nothing_runs(self):
        out = _stop(_Project(self), "-", 0)
        self.assertTrue(_block_payload(out)["reason"].startswith(HEAD))


if __name__ == "__main__":
    unittest.main()
