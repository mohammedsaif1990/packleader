"""A question the owner asked for is not sent back (BL-206)."""

import io
import json
import os
import unittest

from packleader import guard_ask, nag
from tests.support import temp_dir
from tests.test_bl148c import _stop
from tests.test_nag import _block_payload, _nag_env, _write

QUESTION = "Here are three shapes.\n\nWhich one do you want?"


def _transcript(tmp, *texts):
    path = os.path.join(tmp, "session.jsonl")
    rows = [
        {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}
        for text in texts
    ]
    _write(path, "".join(json.dumps(row) + "\n" for row in rows))
    return path


class OwnerAskedForAChoiceTest(unittest.TestCase):
    def test_bl206_t1_only_the_last_message_of_the_owner_counts(self):
        with temp_dir(prefix="pl-test-bl206-") as tmp:
            for texts, want in (
                (("show me examples and let me chose between them",), True),
                (("fix it", "give me some options"), True),
                (("show me 3 options",), True),
                (("give me examples of companies that do this",), False),
                (("let me choose", "go on"), False),
                (("why would you need to ask me before running it",), False),
                ((), False),
            ):
                with self.subTest(texts):
                    self.assertIs(nag._asked_for_choice(_transcript(tmp, *texts)), want)
            self.assertIs(nag._asked_for_choice(os.path.join(tmp, "missing.jsonl")), False)

    def test_bl206_t4_a_message_typed_while_busy_counts(self):
        with temp_dir(prefix="pl-test-bl206-") as tmp:
            path = os.path.join(tmp, "session.jsonl")
            for prompt in ("let me choose", [{"type": "text", "text": "let me choose"}]):
                with self.subTest(prompt):
                    attachment = {"type": "queued_command", "origin": {"kind": "human"}, "prompt": prompt}
                    _write(path, json.dumps({"type": "attachment", "attachment": attachment}) + "\n")
                    self.assertIs(nag._asked_for_choice(path), True)

    def test_bl206_t2_the_closing_question_is_let_through(self):
        with temp_dir(prefix="pl-test-bl206-") as tmp:
            with temp_dir(prefix="pl-test-bl206home-") as home:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [x] done\n")
                with _nag_env(PACKLEADER_NO_FOOTER="1"):
                    reason = _block_payload(
                        _stop(tmp, home, QUESTION, transcript_path=_transcript(tmp, "go on"))
                    )["reason"]
                    self.assertIn("Which one do you want?", reason)
                    asked = _transcript(tmp, "show me examples and let me choose")
                    self.assertEqual(_stop(tmp, home, QUESTION, transcript_path=asked), "")

    def test_bl206_t3_the_dialog_is_shown(self):
        with temp_dir(prefix="pl-test-bl206-") as tmp:
            with temp_dir(prefix="pl-test-bl206home-") as home:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [x] done\n")
                data = {
                    "tool_name": "AskUserQuestion",
                    "tool_input": {"questions": [{"question": "Which shape do you want?"}]},
                    "session_id": "s1",
                    "cwd": tmp,
                    "transcript_path": _transcript(tmp, "let me pick"),
                }
                out = io.StringIO()
                with _nag_env():
                    guard_ask.run(io.StringIO(json.dumps(data)), home=home, out=out)
                self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
