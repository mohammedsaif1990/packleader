"""Stop-hook question check tests for BL-115."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from packleader import nag, rules
from tests.support import temp_dir
from tests.test_nag import _block_payload, _nag_env, _write


ASK = "BL-5 is merged.\n\nShould I continue with BL-6?"
HEAD = 'Packleader: your reply ends by asking the owner: "'
BACKLOG = "- [ ] alpha\n- [ ] beta\n"

CASES = [
    ("BL-5 is merged.\n\nShould I continue with BL-6?", "Should I continue with BL-6?"),
    ("Two ways:\n\nWhich one do you prefer?\n- A: fast\n- B: safe\n", "Which one do you prefer?"),
    (
        "Done with the brief.\n\nWant me to run the tests?\n\n**Done:** brief\n**Ongoing:** nothing\n**Left:** your go for the push",
        "Want me to run the tests?",
    ),
    ("The checks pass.\n\nPush local main to origin/main?", ""),
    ("The old file is unused.\n\nShall I delete it?", ""),
    ("Why did it fail? Because the path was wrong. It is fixed now.", ""),
    ("It works.\n\nLet me know if you want the other variant.", "Let me know if you want the other variant."),
    ("Example:\n```\nwhat?\n```\nAll green.", ""),
    ("All done.\n\n**Done:** x\n**Ongoing:** none\n**Left:** nothing", ""),
    ("Fixed.\n\n**Should I also fix the second one?**", "**Should I also fix the second one?**"),
    ("Fixed.\n\n- Should I also fix the second one?", "- Should I also fix the second one?"),
    ("Finished.\n\nContinue\u061f", "Continue\u061f"),
    ("Finished.\n\nContinue\uff1f", "Continue\uff1f"),
    ("Should I go on?\n\nI recommend option A.\n\nIt is the cheaper one.", ""),
    ("", ""),
    ("The checks pass and 7 commits wait.\n\nShould I push now?\n\nLet me know.", ""),
    ("BL-5 is merged and pushed.\n\nWhat next?", "What next?"),
    ("I can do A or B.\n\nWhich one?\n\nLet me know.", "Let me know."),
    ("**Left:** shall I go on?", ""),
    ("Fixed.\r\n\r\nShould I go on?\r\n", "Should I go on?"),
]


@contextlib.contextmanager
def _env(**overrides):
    with _nag_env():
        os.environ.pop("PACKLEADER_NO_DECIDE", None)
        os.environ.pop("PACKLEADER_NO_PARALLEL_NAG", None)
        for key, value in overrides.items():
            os.environ[key] = value
        yield


def _stop(tmp, htmp, message=None, **extra):
    data = {"session_id": "s1", "cwd": tmp}
    if message is not None:
        data["last_assistant_message"] = message
    data.update(extra)
    out = io.StringIO()
    code = nag.run(io.StringIO(json.dumps(data)), home=htmp, out=out)
    assert code == 0
    return out.getvalue()


@contextlib.contextmanager
def _dirs():
    with temp_dir(prefix="pl-test-bl115-") as tmp:
        with temp_dir(prefix="pl-test-bl115-") as htmp:
            yield (tmp, htmp)


class Bl115Test(unittest.TestCase):
    def test_bl115_t1_rules_v10_decide_rule(self):
        self.assertEqual(rules.RULES_VERSION, 12)
        block = rules.render()
        self.assertTrue(block.startswith("<!-- packleader:rules begin v12 -->"))
        lines = block.split("\n")
        i = lines.index(
            "- When nothing is running, take the next open task from the backlog instead of waiting."
        )
        want = [
            "- Decide and go on: do not ask the owner what to do next, which option to take or whether to continue. Take the",
            "  option you would recommend, write one line `Decided: <what>, because <why>` and carry on.",
            "  Ask only for what is the owner's: a push, merge, release, tag or deploy that `pl policy show` does not already",
            "  allow; deleting or overwriting what you did not create; spending money; installing or downloading a tool; a",
            "  secret or access you lack; every `stop_for` item.",
            "  Leftovers your tools rebuild are yours to clear: a lock file no running process holds, a cache, build output,",
            "  temporary files.",
            "  When you must ask, first finish all work that does not depend on the answer, then put the question last.",
        ]
        self.assertEqual(lines[i + 1 : i + 9], want)
        for line in want:
            self.assertLessEqual(len(line), 120)
        self.assertTrue(lines[i + 9].startswith("- Finish an implemented round"))

    def test_bl115_t2_open_question_table(self):
        for text, want in CASES:
            with self.subTest(text=text):
                self.assertEqual(nag._open_question(text), want)
        for value in (None, 5, ["Should I go on?"], {"a": 1}):
            with self.subTest(value=value):
                self.assertEqual(nag._open_question(value), "")

    def test_bl115_t3_block_in_a_folder_project(self):
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                payload = _block_payload(_stop(tmp, htmp, ASK))
        reason = payload["reason"]
        self.assertTrue(reason.startswith(HEAD + 'Should I continue with BL-6?"'))
        self.assertEqual(len(reason.split("\n")), 5)
        self.assertIn("`Decided: <what>, because <why>`", reason)
        self.assertIn("`pl policy show`", reason)
        self.assertIn("`stop_for`", reason)
        self.assertIn("ask it once more as the last paragraph", reason)
        self.assertIn("say so in one line and stop", reason)
        self.assertFalse(os.path.exists(os.path.join(htmp, ".packleader")))

    def test_bl115_t4_question_first_then_backlog(self):
        with _dirs() as (tmp, htmp):
            _write(os.path.join(tmp, "BACKLOG.md"), BACKLOG)
            with _env():
                reason = _block_payload(_stop(tmp, htmp, ASK))["reason"]
            self.assertTrue(reason.startswith(HEAD))
            self.assertNotIn("- alpha", reason)
            self.assertFalse(
                os.path.exists(os.path.join(htmp, ".packleader", "nag", "s1.json"))
            )
        with _dirs() as (tmp, htmp):
            _write(os.path.join(tmp, "BACKLOG.md"), BACKLOG)
            with _env():
                reason = _block_payload(
                    _stop(tmp, htmp, "The checks pass.\n\nPush local main to origin/main?")
                )["reason"]
            self.assertIn("- alpha", reason)
            self.assertNotIn("your reply ends by asking", reason)
        with _dirs() as (tmp, htmp):
            other = os.path.join(htmp, "other.md")
            _write(other, BACKLOG)
            with _env(PACKLEADER_BACKLOG=other):
                reason = _block_payload(_stop(tmp, htmp, ASK))["reason"]
            self.assertTrue(reason.startswith(HEAD))

    def test_bl115_t5_off_switches(self):
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                payload = _block_payload(_stop(tmp, htmp, ASK))
            self.assertTrue(payload["reason"].startswith(HEAD))
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env(PACKLEADER_NO_DECIDE="1"):
                self.assertEqual(_stop(tmp, htmp, ASK), "")
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env(PACKLEADER_NO_NAG="1"):
                self.assertEqual(_stop(tmp, htmp, ASK), "")
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                self.assertEqual(_stop(tmp, htmp, ASK, stop_hook_active=True), "")
        with _dirs() as (tmp, htmp):
            with _env():
                self.assertEqual(_stop(tmp, htmp, ASK), "")
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            with _env():
                self.assertEqual(_stop(tmp, htmp, ASK), "")
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                self.assertEqual(_stop(tmp, htmp), "")
        for value in (None, 5, ["Should I go on?"]):
            with _dirs() as (tmp, htmp):
                os.mkdir(os.path.join(tmp, ".packleader"))
                _write(os.path.join(tmp, ".packleader", "product.toml"), "")
                with _env():
                    self.assertEqual(
                        _stop(tmp, htmp, last_assistant_message=value), ""
                    )
        with _dirs() as (tmp, htmp):
            _write(os.path.join(tmp, "BACKLOG.md"), BACKLOG)
            with _env(PACKLEADER_NO_DECIDE="1"):
                reason = _block_payload(_stop(tmp, htmp, ASK))["reason"]
            self.assertIn("- alpha", reason)
            self.assertFalse(reason.startswith(HEAD))

    def test_bl115_t6_long_question_is_cut(self):
        question = "Shall I go " + "a" * 238 + "?"
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                reason = _block_payload(
                    _stop(tmp, htmp, "Fixed.\n\n" + question)
                )["reason"]
        first = question[:200]
        self.assertEqual(reason.split("\n")[0], HEAD + first + '..."')
        question = "Shall I go " + "a" * 188 + "?"
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                reason = _block_payload(
                    _stop(tmp, htmp, "Fixed.\n\n" + question)
                )["reason"]
        self.assertEqual(reason.split("\n")[0], HEAD + question + '"')

    def test_bl115_t7_update_offer_is_added(self):
        with _dirs() as (tmp, htmp):
            os.mkdir(os.path.join(tmp, ".packleader"))
            _write(os.path.join(tmp, ".packleader", "product.toml"), "")
            with _env():
                with mock.patch.object(
                    nag.offer, "message", return_value="NOTE-115"
                ):
                    payload = _block_payload(_stop(tmp, htmp, ASK))
        self.assertTrue(payload["reason"].startswith(HEAD))
        self.assertTrue(
            payload["reason"].endswith("\nTell the owner in your reply: NOTE-115")
        )


if __name__ == "__main__":
    unittest.main()
