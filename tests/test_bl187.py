"""BL-187 send-back once and owner items tests."""

import io
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from packleader import health, nag
from tests.support import temp_dir
from tests.test_bl148c import MINIMAL_TOML
from tests.test_bl148e import _assistant_record, _text_block, _write_session


END = "\n\n**Done:** a\n\n**Ongoing:** b\n\n**Left:** from you: a yes for the two branches."
ASK = "May I create the two new branches from main in the work copy?" + END
TOLD = "Stop hook feedback:\n" + nag._model_reason(0.9)


def _owner(text="go on"):
    return {
        "type": "user",
        "origin": {"kind": "human"},
        "message": {"role": "user", "content": text},
    }


def _reply(text):
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def _told(text=TOLD):
    return {
        "type": "user",
        "isMeta": True,
        "message": {"role": "user", "content": [{"type": "text", "text": text}]},
    }


class Case(unittest.TestCase):
    def setUp(self):
        self._patch = mock.patch.dict(os.environ)
        self._patch.start()
        for key in list(os.environ.keys()):
            if key.startswith("PACKLEADER_"):
                del os.environ[key]
        self.tmp = tempfile.mkdtemp(prefix="pl-test-bl187-")
        self.home = tempfile.mkdtemp(prefix="pl-test-bl187-home-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(self._patch.stop)
        self.asked = 0

    def toml(self, text):
        target_dir = os.path.join(self.tmp, ".packleader")
        os.makedirs(target_dir, exist_ok=True)
        with open(os.path.join(target_dir, "product.toml"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(MINIMAL_TOML + "\n" + text)

    def stop(self, records, reply, p=0.9, **more):
        transcript = os.path.join(self.tmp, "transcript.jsonl")
        with open(transcript, "w", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record) + "\n")
        data = {
            "cwd": self.tmp,
            "transcript_path": transcript,
            "last_assistant_message": reply,
            "session_id": "s",
        }
        data.update(more)
        out = io.StringIO()
        with mock.patch("packleader.nag_model.ask") as asked:
            asked.return_value = p
            code = nag.run(io.StringIO(json.dumps(data)), home=self.home, out=out)
        self.assertEqual(code, 0)
        self.asked = asked.call_count
        text = out.getvalue().strip()
        if text == "":
            return ""
        payload = json.loads(text.splitlines()[0])
        return payload.get("reason", "")


class RepeatTest(Case):
    def test_bl187_t1_model_send_back_once(self):
        self.toml('[nag]\nmodel = "gemini"\n')
        reason = self.stop([_owner(), _reply(ASK)], ASK)
        self.assertIn("asks the owner something", reason)
        again = "The survey still runs." + END
        reason2 = self.stop([_owner(), _reply(ASK), _told(), _reply("I need it."), _reply(again)], again)
        self.assertEqual(reason2, "")
        # The model is asked again (BL-204: it also reads whether work is left), but the question is not sent back.
        self.assertEqual(self.asked, 1)
        with open(os.path.join(self.home, ".packleader", "nag", "decisions.jsonl"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(len(lines), 2)

    def test_bl187_t2_the_owner_wrote_again(self):
        self.toml('[nag]\nmodel = "gemini"\n')
        again = "The survey still runs." + END
        reason = self.stop([_owner(), _reply(ASK), _told(), _owner("and now?")], again)
        self.assertIn("asks the owner something", reason)
        attach = {
            "type": "attachment",
            "attachment": {
                "type": "queued_command",
                "origin": {"kind": "human"},
                "prompt": "do x",
            },
        }
        reason2 = self.stop([_owner(), _reply(ASK), _told(), attach], again)
        self.assertIn("asks the owner something", reason2)

    def test_bl187_t3_a_new_question_goes_back(self):
        self.toml('[nag]\nmodel = "gemini"\n')
        newq = "Shall I start with the parser or the printer?" + END
        reason = self.stop([_owner(), _reply(ASK), _told()], newq)
        self.assertIn("asks the owner something", reason)
        similar = "May I create the two new branches from main now?" + END
        reason2 = self.stop([_owner(), _reply(ASK), _told()], similar)
        self.assertEqual(reason2, "")

    def test_bl187_t4_built_in_check(self):
        self.toml("")
        ask = "Shall I start with the parser or the printer?" + END
        reason = self.stop([_owner()], ask)
        self.assertIn("ends by asking the owner", reason)
        told_text = "Stop hook feedback:\n" + nag._decide_reason("Shall I start?")
        reason2 = self.stop([_owner(), _reply(ask), _told(told_text), _reply("Yes.")], ask)
        self.assertEqual(reason2, "")

    def test_bl187_t5_unknown_owner_or_other_send_back(self):
        self.toml('[nag]\nmodel = "gemini"\n')
        reason = self.stop([_reply(ASK), _told()], ASK)
        self.assertIn("asks the owner something", reason)
        reason2 = self.stop([_owner(), _reply(ASK), _told("Packleader: your reply has no footer.")], ASK)
        self.assertIn("asks the owner something", reason2)
        reason3 = self.stop([_owner(), _reply(ASK), _reply(TOLD)], ASK)
        self.assertIn("asks the owner something", reason3)
        with mock.patch.object(nag, "_BACK_MAX", 10):
            reason4 = self.stop([_owner(), _reply(ASK), _told(), _reply(ASK)], ASK)
        self.assertIn("asks the owner something", reason4)

    def test_bl187_t6_lines_back(self):
        self.toml("")
        path = os.path.join(self.tmp, "t.jsonl")
        with open(path, "wb") as handle:
            handle.write(b"one\n\ntwo is longer\nthree")
        want = [b"three", b"two is longer", b"", b"one"]
        for size in (1, 4, 7, 100):
            with mock.patch.object(nag, "_BLOCK", size):
                self.assertEqual(list(nag._lines_back(path)), want)


class OwnerItemTest(Case):
    def test_bl187_t7_extra_stop_for_in_the_built_in_check(self):
        self.toml("")
        first = "Shall I create the two branches for the health scan?" + END
        reason = self.stop([_owner()], first)
        self.assertIn("ends by asking the owner", reason)
        self.toml('[policy]\nextra_stop_for = ["creating a branch"]\n')
        reason2 = self.stop([_owner()], first)
        self.assertEqual(reason2, "")
        other = "Shall I create the new screen now?" + END
        reason3 = self.stop([_owner()], other)
        self.assertIn("ends by asking the owner", reason3)

    def test_bl187_t9_extra_stop_for_in_the_health_trend(self):
        self.toml("")
        day = datetime.now(timezone.utc).date()
        day_s = day.isoformat()
        text = "Shall I create the two branches for the health scan?" + END
        with temp_dir(prefix="pl-test-bl187-t9-home-") as home:
            _write_session(home, "s", self.tmp, day, [_assistant_record(self.tmp, day_s, "u1", [_text_block(text)])])
            data = health.collect(self.tmp, home=home, days=1, trend=True)
            self.assertEqual(data["trend"][0]["asks_go"], 1)
            self.toml('[policy]\nextra_stop_for = ["creating a branch"]\n')
            data2 = health.collect(self.tmp, home=home, days=1, trend=True)
            self.assertEqual(data2["trend"][0]["asks_go"], 0)


class AllWaitTest(Case):
    def test_bl187_t8_every_open_item_waits(self):
        self.toml("")
        with open(os.path.join(self.tmp, "BACKLOG.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("- [ ] alpha | pl | P2 | lean\n")
        end = "\n\n**Done:** x\n\n**Ongoing:** none\n\n**Left:** alpha"
        ok = "All fine." + end
        every = "Every open item depends on the running work." + end
        not_every = "Not every open item depends on the running work." + end
        with mock.patch.object(nag, "_pending_tasks", return_value=1):
            reason_ok = self.stop([], ok, session_id="s1")
            self.assertIn("job or background task is running", reason_ok)
            reason_every = self.stop([], every, session_id="s2")
            self.assertEqual(reason_every, "")
            reason_not = self.stop([], not_every, session_id="s3")
            self.assertIn("job or background task is running", reason_not)
        reason_plain = self.stop([], not_every, session_id="s4")
        self.assertIn("no job", reason_plain.lower())


if __name__ == "__main__":
    unittest.main()
