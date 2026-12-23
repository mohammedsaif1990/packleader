"""BL-169: a stopped task has ended; the footer names the missing label."""

import json
import os
import unittest
from datetime import datetime, timedelta, timezone

from packleader import blocks, health, nag
from tests.support import temp_dir
from tests.test_bl143 import _footer_findings, _text, _user
from tests.test_bl143 import _write as _write_session
from tests.test_bl148c import _stop
from tests.test_nag import _block_payload, _nag_env, _write
from tests.test_nag_busy import _agent_launch, _iso_moment, _shell_launch


def _stopped(task_id, moment, message="Successfully stopped task: %s (sleep 9)"):
    return {
        "type": "user",
        "timestamp": _iso_moment(moment),
        "toolUseResult": {
            "message": message % task_id,
            "task_id": task_id,
            "task_type": "local_bash",
            "command": "sleep 9",
        },
        "message": {"role": "user", "content": "stop notice"},
    }


class Bl169Test(unittest.TestCase):
    def test_bl169_t1_stopped_task_has_ended(self):
        launch = datetime.now(timezone.utc) - timedelta(minutes=2)
        stop = launch + timedelta(seconds=5)
        now = (launch + timedelta(minutes=1)).timestamp()
        rows = [
            ("shell_stopped", [_shell_launch("b1", launch), _stopped("b1", stop)], 0),
            ("agent_stopped", [_agent_launch("a1", launch), _stopped("a1", stop)], 0),
            ("other_stopped", [_shell_launch("b1", launch), _stopped("b2", stop)], 1),
            (
                "other_message",
                [
                    _shell_launch("b1", launch),
                    _stopped("b1", stop, message="Asked about task: %s"),
                ],
                1,
            ),
        ]
        for name, records, want in rows:
            with self.subTest(name):
                with temp_dir(prefix="pl-test-bl169-t1-") as tmp:
                    path = os.path.join(tmp, "transcript.jsonl")
                    _write(
                        path, "".join(json.dumps(record) + "\n" for record in records)
                    )
                    self.assertEqual(nag._pending_tasks(path, now=now), want)

    def test_bl169_t2_label_with_a_remark(self):
        rows = [
            ("plain", "**Done:** x\n**Left:** y", []),
            ("remark", "**Done (today):** x\n**Left (needs you):** y", []),
            ("marks_remark", "**Done** (2 of 3): x\n- Left (owner: push): y", []),
            ("bare_remark", "**Done:** x\n**Left for you:** y", ["Left"]),
            (
                "split",
                "Nothing is left (I think)\nDone (all\nof it): x",
                ["Done", "Left"],
            ),
            ("dash", "-", []),
            ("blank", " \n", []),
            ("word", "ok", ["Done", "Left"]),
        ]
        for name, text, want in rows:
            with self.subTest(name):
                self.assertEqual(nag.footer_gap(text), want)

    def test_bl169_t3_hook_names_the_missing_label(self):
        with temp_dir(prefix="pl-test-bl169-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl169-t3home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [x] done\n")
                cases = [
                    ("both_missing", "All done.", "**Done:** or **Left:**"),
                    (
                        "left_missing",
                        "Update.\n\n**Done:** x\n**Ongoing:** y",
                        "**Left:**",
                    ),
                    (
                        "done_missing",
                        "Update.\n\n**Ongoing:** y\n**Left:** z",
                        "**Done:**",
                    ),
                ]
                for name, message, names in cases:
                    with self.subTest(name):
                        with _nag_env(PACKLEADER_NO_FOOTER=""):
                            reason = _block_payload(_stop(tmp, htmp, message))["reason"]
                        self.assertTrue(
                            reason.startswith(
                                "Packleader: your reply has no footer."
                                " No line starts with %s (a remark" % names
                            )
                        )
                        self.assertIn("send only the corrected ending", reason)
                with self.subTest("remark_ok"):
                    with _nag_env(PACKLEADER_NO_FOOTER=""):
                        self.assertEqual(
                            _stop(
                                tmp,
                                htmp,
                                "Update.\n\n**Done:** x\n**Left (needs you):** y",
                            ),
                            "",
                        )
                with self.subTest("dash_ok"):
                    with _nag_env(PACKLEADER_NO_FOOTER=""):
                        self.assertEqual(_stop(tmp, htmp, "-"), "")

    def test_bl169_t4_remark_keeps_the_other_checks(self):
        kind, line = blocks.handoff(
            "**Left (needs you):** tell me when the memory is free"
        )
        self.assertEqual(
            (kind, line),
            ("memory", "**Left (needs you):** tell me when the memory is free"),
        )
        self.assertEqual(
            nag._open_question(
                "Which one do you want?\n\n"
                "**Done:** a\n"
                "**Ongoing:** b\n"
                "**Left (you):** which name?"
            ),
            "Which one do you want?",
        )

    def test_bl169_t5_health_reads_the_footer_the_same_way(self):
        rows = [
            ("plain", "**Done**: a\n**Left**: b", 0),
            ("remark", "**Done (today):** a\n**Left:** b", 0),
            ("dash", "-", 0),
            ("missing", "all fine", 1),
        ]
        for name, reply, want in rows:
            with self.subTest(name):
                with temp_dir(prefix="pl-test-bl169-t5-") as tmp:
                    with temp_dir(prefix="pl-test-bl169-t5home-") as home:
                        _write_session(
                            home, tmp, "s.jsonl", [_user("please check"), _text(reply)]
                        )
                        data = health.collect(tmp, home=home, days=7)
                        self.assertEqual(len(_footer_findings(data)), want)


if __name__ == "__main__":
    unittest.main()
