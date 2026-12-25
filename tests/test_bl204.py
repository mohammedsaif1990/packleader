"""The stop hook keeps a working session going and leaves leftovers to it (BL-204)."""

import io
import json
import os
import unittest
from unittest import mock

from packleader import guard_ask, nag, nag_model, rules
from tests.support import temp_dir
from tests.test_bl149a import _fake_urlopen, _pack_gemini
from tests.test_nag import _block_payload, _nag_env, _write

PRODUCT = 'version = "0.0.1"\nschema = 1\nproduct = "p"\n'
HEAD = "Packleader: before you stop, check three things and act on them."
WORK_HEAD = "Packleader: your reply leaves work you can do now"


def _owner(entry="cli"):
    return {"type": "user", "entrypoint": entry, "origin": {"kind": "human"}, "message": {"content": "go"}}


def _tool(entry="cli"):
    block = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}
    return {"type": "assistant", "entrypoint": entry, "message": {"content": [block]}}


def _say(text, entry="cli"):
    return {"type": "assistant", "entrypoint": entry, "message": {"content": [{"type": "text", "text": text}]}}


def _sent_back(entry="cli"):
    text = "Stop hook feedback:\n" + HEAD
    return {"type": "user", "entrypoint": entry, "isMeta": True, "message": {"content": text}}


class _Project:
    """A project folder, a home folder and a transcript, with the Stop hook run on them."""

    def __init__(self, test, backlog=None, pack=True):
        self.ctx = [temp_dir(prefix="pl-test-bl204-"), temp_dir(prefix="pl-test-bl204home-")]
        self.root, self.home = [c.__enter__() for c in self.ctx]
        for c in self.ctx:
            test.addCleanup(c.__exit__, None, None, None)
        if pack:
            os.mkdir(os.path.join(self.root, ".packleader"))
            _write(os.path.join(self.root, ".packleader", "product.toml"), PRODUCT)
        if backlog:
            _write(os.path.join(self.root, "BACKLOG.md"), backlog)
        self.transcript = os.path.join(self.home, "session.jsonl")

    def stop(self, records, message, active=False):
        _write(self.transcript, "".join(json.dumps(r) + "\n" for r in records))
        data = {
            "session_id": "s1",
            "cwd": self.root,
            "transcript_path": self.transcript,
            "last_assistant_message": message,
            "stop_hook_active": active,
        }
        out = io.StringIO()
        nag.run(io.StringIO(json.dumps(data)), home=self.home, out=out)
        return out.getvalue()


class KeepGoingTest(unittest.TestCase):
    def test_bl204_t1_first_stop_after_work_is_asked(self):
        with _nag_env():
            p = _Project(self)
            out = p.stop([_owner(), _tool(), _say("Merged.")], "Merged.")
            reason = _block_payload(out)["reason"]
            self.assertEqual(reason.split("\n")[0], HEAD)
            self.assertIn("2. Is there other work you can do now", reason)
            self.assertIn("3. Should you really stop?", reason)

    def test_bl204_t2_sent_back_again_after_more_work(self):
        with _nag_env():
            p = _Project(self)
            records = [_owner(), _tool(), _say("Merged."), _sent_back(), _tool(), _say("Tested.")]
            out = p.stop(records, "Tested.", active=True)
            self.assertEqual(_block_payload(out)["reason"].split("\n")[0], HEAD)

    def test_bl204_t3_answer_without_a_tool_stops(self):
        with _nag_env():
            p = _Project(self, backlog="- [ ] alpha\n")
            records = [_owner(), _tool(), _say("Merged."), _sent_back(), _say("All waits on you.")]
            self.assertEqual(p.stop(records, "All waits on you.", active=True), "")

    def test_bl204_t4_no_work_headless_or_switched_off(self):
        with _nag_env():
            p = _Project(self)
            self.assertEqual(p.stop([_owner(), _say("It is 4.")], "It is 4."), "")
            headless = [_owner("sdk-cli"), _tool("sdk-cli"), _say("Verdict: 9.", "sdk-cli")]
            self.assertEqual(p.stop(headless, "Verdict: 9."), "")
        with _nag_env(PACKLEADER_NO_KEEP_GOING="1"):
            p = _Project(self)
            self.assertEqual(p.stop([_owner(), _tool(), _say("Merged.")], "Merged."), "")

    def test_bl204_t5_backlog_reminder_goes_on_while_work_goes_on(self):
        with _nag_env():
            p = _Project(self, backlog="- [ ] alpha\n")
            records = [_owner(), _tool(), _say("One.")]
            for n in range(4):
                out = p.stop(records, "One.", active=n > 0)
                reason = _block_payload(out)["reason"]
                self.assertIn("- alpha", reason)
                self.assertIn(HEAD, reason)
                records += [_sent_back(), _tool(), _say("One.")]


class ModelTest(unittest.TestCase):
    def _run(self, records, message, p_ask, p_work, active=False):
        p = _Project(self, pack=False)
        _pack_gemini(p.root)
        numbers = p_work if isinstance(p_work, tuple) else (p_work,) * 3
        answers = {"self_ask": {"noul": p_ask}}
        answers.update({"work_left_%d" % n: {"noul": value} for n, value in enumerate(numbers, 1)})
        with _nag_env(GEMINI_API_KEY="test-key"):
            with mock.patch.object(nag_model.urllib.request, "urlopen", _fake_urlopen({"answers": answers})):
                return p.stop(records, message, active=active)

    def test_bl204_t6_work_left_is_sent_back(self):
        out = self._run([_owner(), _say("I would fix it next.")], "I would fix it next.", 0.1, (0.0, 0.3, 0.4))
        reason = _block_payload(out)["reason"]
        self.assertTrue(reason.startswith(WORK_HEAD))
        self.assertIn("2. Is there other work you can do now", reason)

    def test_bl204_t7_words_only_answer_is_sent_back_twice_at_most(self):
        once = [_owner(), _tool(), _say("Done."), _sent_back(), _say("Shall I go on?")]
        out = self._run(once, "Shall I go on?", 0.9, 0.1, active=True)
        self.assertIn("asks the owner something you can decide yourself", _block_payload(out)["reason"])
        twice = once + [_sent_back(), _say("Do you want more?")]
        self.assertEqual(self._run(twice, "Do you want more?", 0.9, 0.9, active=True), "")

    def test_bl204_t8_low_numbers_let_a_words_only_answer_stop(self):
        records = [_owner(), _tool(), _say("Done."), _sent_back(), _say("All waits on you.")]
        self.assertEqual(self._run(records, "All waits on you.", 0.1, 0.1, active=True), "")
        headless = [_owner("sdk-cli"), _say("I would fix it next.", "sdk-cli")]
        self.assertEqual(self._run(headless, "I would fix it next.", 0.1, 0.9), "")


class SmallThingsTest(unittest.TestCase):
    def _guard(self, questions):
        p = _Project(self)
        data = {
            "tool_name": "AskUserQuestion",
            "session_id": "s1",
            "cwd": p.root,
            "tool_input": {"questions": [{"question": q, "header": "h", "options": []} for q in questions]},
        }
        out = io.StringIO()
        with _nag_env():
            guard_ask.run(io.StringIO(json.dumps(data)), home=p.home, out=out)
        return out.getvalue()

    def test_bl204_t9_dialog_that_mixes_both_is_refused_once(self):
        out = self._guard(["Deploy the fix tonight?", "Which backup shape should I plan?"])
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(
            reason.split("\n")[0],
            'Packleader: this question to the owner was not shown: "Which backup shape should I plan?"',
        )
        self.assertIn("The other questions of that dialog are the owner's", reason)
        self.assertEqual(self._guard(["Deploy the fix tonight?", "Push main now?"]), "")

    def test_bl204_t10_leftovers_are_the_sessions(self):
        line = "a lock file no running process holds"
        self.assertEqual(rules.RULES_VERSION, 12)
        self.assertIn(line, rules.render())
        self.assertIn(line, nag._decide_reason("Go on?"))
        self.assertIn(line, guard_ask._OWNER_LINE)
        self.assertIn("a stale lock file, a cache, build output, temporary files) is not owner-only", nag_model.QUESTION)


if __name__ == "__main__":
    unittest.main()
