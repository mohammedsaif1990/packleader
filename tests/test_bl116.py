"""Ask-the-user guard hook tests for BL-116."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, guard_ask, health, nag, rules
from tests.support import temp_dir
from tests.test_health import _hooks


@contextlib.contextmanager
def _env():
    with mock.patch.dict(os.environ):
        os.environ.pop("PACKLEADER_NO_DECIDE", None)
        os.environ.pop("PACKLEADER_BACKLOG", None)
        os.environ.pop("PACKLEADER_NO_HOOK", None)
        os.environ.pop("PACKLEADER_NO_GUARD", None)
        yield


def _payload(tmp, question="Which way should I go?", labels=("Option A", "Option B"), **extra):
    data = {
        "session_id": "s1",
        "cwd": tmp,
        "tool_name": "AskUserQuestion",
        "tool_input": {
            "questions": [
                {
                    "question": question,
                    "header": "Way",
                    "options": [
                        {"label": label, "description": "text"}
                        for label in labels
                    ],
                    "multiSelect": False,
                }
            ]
        },
    }
    data.update(extra)
    return json.dumps(data)


def _run(text, home, now=1000.0):
    out = io.StringIO()
    code = guard_ask.run(io.StringIO(text), home=home, out=out, now=now)
    assert code == 0
    return out.getvalue()


def _reason_of(out_text):
    lines = out_text.strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    specific = payload["hookSpecificOutput"]
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "deny"
    return specific["permissionDecisionReason"]


def _project(tmp):
    with open(
        os.path.join(tmp, "BACKLOG.md"), "w", encoding="utf-8", newline="\n"
    ) as handle:
        handle.write("- [ ] alpha\n")


def _state(home):
    return Path(home) / ".packleader" / "ask" / "s1.json"


def _ask(tmp, questions):
    return json.dumps(
        {
            "session_id": "s1",
            "cwd": tmp,
            "tool_name": "AskUserQuestion",
            "tool_input": {
                "questions": [
                    {
                        "question": question,
                        "header": "Way",
                        "options": [
                            {"label": "Option A", "description": "text"}
                        ],
                        "multiSelect": False,
                    }
                    for question in questions
                ]
            },
        }
    )


class Bl116Test(unittest.TestCase):
    def test_bl116_t1_first_ask_refused_same_ask_shown(self):
        with _env():
            with temp_dir(prefix="pl-test-bl116-t1-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t1home-") as home:
                    _project(tmp)
                    reason = _reason_of(_run(_payload(tmp), home))
                    lines = reason.splitlines()
                    self.assertEqual(len(lines), 4)
                    self.assertEqual(
                        lines[0],
                        'Packleader: this question to the owner was not shown:'
                        ' "Which way should I go?"',
                    )
                    found = json.loads(
                        _state(home).read_text(encoding="utf-8")
                    )
                    self.assertEqual(found["denied"], 1)
                    self.assertEqual(found["at"], 1000.0)
                    self.assertEqual(
                        _run(_payload(tmp), home, now=1005.0), ""
                    )
                    self.assertFalse(_state(home).exists())
                    _reason_of(_run(_payload(tmp), home, now=1010.0))

    def test_bl116_t2_owner_item_is_shown(self):
        with _env():
            with temp_dir(prefix="pl-test-bl116-t2a-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t2ahome-") as home:
                    _project(tmp)
                    text = _payload(tmp, "Should I push the branch now?")
                    self.assertEqual(_run(text, home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t2b-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t2bhome-") as home:
                    _project(tmp)
                    text = _payload(
                        tmp, "Which one?", ("Delete the old file", "Keep it")
                    )
                    self.assertEqual(_run(text, home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t2c-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t2chome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    data["tool_input"]["questions"][0]["header"] = "Release"
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t2d-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t2dhome-") as home:
                    _project(tmp)
                    text = json.dumps(
                        {
                            "session_id": "s1",
                            "cwd": tmp,
                            "tool_name": "AskUserQuestion",
                            "tool_input": {
                                "questions": [
                                    {
                                        "question": "Which one?",
                                        "header": "Way",
                                        "options": [
                                            {
                                                "label": "Option A",
                                                "description": "push it later",
                                            }
                                        ],
                                        "multiSelect": False,
                                    }
                                ]
                            },
                        }
                    )
                    _reason_of(_run(text, home))

    def test_bl116_t3_shown_when_not_ours(self):
        with _env():
            with temp_dir(prefix="pl-test-bl116-t3-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3home-") as home:
                    _project(tmp)
                    _reason_of(_run(_payload(tmp), home))
            with temp_dir(prefix="pl-test-bl116-t3plain-") as plain:
                with temp_dir(prefix="pl-test-bl116-t3plainhome-") as home:
                    self.assertEqual(_run(_payload(plain), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3pack-") as pack:
                os.mkdir(os.path.join(pack, ".packleader"))
                with temp_dir(prefix="pl-test-bl116-t3packhome-") as home:
                    self.assertEqual(_run(_payload(pack), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3off-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3offhome-") as home:
                    _project(tmp)
                    with mock.patch.dict(
                        os.environ, {"PACKLEADER_NO_DECIDE": "1"}
                    ):
                        self.assertEqual(_run(_payload(tmp), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3tool-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3toolhome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    data["tool_name"] = "Bash"
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            for name, stdin_text in (
                ("not_json", "not json"),
                ("array", "[]"),
                ("empty", ""),
            ):
                with self.subTest(name=name):
                    with temp_dir(prefix="pl-test-bl116-t3bad-") as tmp:
                        with temp_dir(
                            prefix="pl-test-bl116-t3badhome-"
                        ) as home:
                            _project(tmp)
                            self.assertEqual(_run(stdin_text, home), "")
                            self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3input-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3inputhome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    data["tool_input"] = "x"
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3empty-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3emptyhome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    data["tool_input"] = {"questions": []}
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3num-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3numhome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    data["tool_input"]["questions"][0]["question"] = 5
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3nosid-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3nosidhome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    del data["session_id"]
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3badsid-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3badsidhome-") as home:
                    _project(tmp)
                    data = json.loads(_payload(tmp))
                    data["session_id"] = "bad/id"
                    self.assertEqual(_run(json.dumps(data), home), "")
                    self.assertFalse(_state(home).exists())
            with temp_dir(prefix="pl-test-bl116-t3toml-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3tomlhome-") as home:
                    target = os.path.join(tmp, ".packleader", "product.toml")
                    os.mkdir(os.path.join(tmp, ".packleader"))
                    with open(target, "w", encoding="utf-8", newline="") as handle:
                        handle.write("x = 1\n")
                    _reason_of(_run(_payload(tmp), home))
            with temp_dir(prefix="pl-test-bl116-t3env-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t3envhome-") as home:
                    with temp_dir(prefix="pl-test-bl116-t3other-") as other:
                        marker = os.path.join(other, "BACKLOG.md")
                        with open(marker, "w", encoding="utf-8", newline="") as handle:
                            handle.write("- [ ] alpha\n")
                        with mock.patch.dict(
                            os.environ, {"PACKLEADER_BACKLOG": marker}
                        ):
                            _reason_of(_run(_payload(tmp), home))

    def test_bl116_t4_limits(self):
        self.assertEqual(guard_ask.ASK_LIMIT, 2)
        self.assertEqual(guard_ask.ASK_WINDOW_S, 600)
        with _env():
            with temp_dir(prefix="pl-test-bl116-t4-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t4home-") as home:
                    _project(tmp)
                    _reason_of(_run(_payload(tmp, "First way?"), home, now=1000.0))
                    _reason_of(_run(_payload(tmp, "Second way?"), home, now=1010.0))
                    found = json.loads(
                        _state(home).read_text(encoding="utf-8")
                    )
                    self.assertEqual(found["denied"], 2)
                    self.assertEqual(
                        _run(_payload(tmp, "Third way?"), home, now=1020.0), ""
                    )
                    self.assertFalse(_state(home).exists())
                    _reason_of(_run(_payload(tmp, "Fourth way?"), home, now=1030.0))
                    found = json.loads(
                        _state(home).read_text(encoding="utf-8")
                    )
                    self.assertEqual(found["denied"], 1)
            with temp_dir(prefix="pl-test-bl116-t4b-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t4bhome-") as home:
                    _project(tmp)
                    _reason_of(_run(_payload(tmp), home, now=1000.0))
                    _reason_of(
                        _run(
                            _payload(tmp),
                            home,
                            now=1000.0 + guard_ask.ASK_WINDOW_S,
                        )
                    )
                    found = json.loads(
                        _state(home).read_text(encoding="utf-8")
                    )
                    self.assertEqual(found["denied"], 1)
            with temp_dir(prefix="pl-test-bl116-t4c-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t4chome-") as home:
                    _project(tmp)
                    state = _state(home)
                    state.parent.mkdir(parents=True, exist_ok=True)
                    with open(state, "w", encoding="utf-8", newline="") as handle:
                        handle.write("not json")
                    _reason_of(_run(_payload(tmp), home))
                    json.loads(state.read_text(encoding="utf-8"))
            with temp_dir(prefix="pl-test-bl116-t4d-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t4dhome-") as home:
                    _project(tmp)
                    ask_dir = Path(home) / ".packleader" / "ask"
                    ask_dir.parent.mkdir(parents=True, exist_ok=True)
                    with open(ask_dir, "w", encoding="utf-8", newline="") as handle:
                        handle.write("x")
                    self.assertEqual(_run(_payload(tmp), home), "")
                    self.assertFalse(_state(home).exists())

    def test_bl116_t5_long_question_and_two_questions(self):
        with _env():
            with temp_dir(prefix="pl-test-bl116-t5-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t5home-") as home:
                    _project(tmp)
                    long_question = "q" * 250
                    reason = _reason_of(_run(_payload(tmp, long_question), home))
                    first = reason.splitlines()[0]
                    self.assertEqual(
                        first,
                        'Packleader: this question to the owner was not shown: "'
                        + "q" * 200
                        + '..."',
                    )
                    self.assertNotIn("q" * 201, first)
            with temp_dir(prefix="pl-test-bl116-t5b-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t5bhome-") as home:
                    _project(tmp)
                    reason = _reason_of(_run(_ask(tmp, ["A way?", "B way?"]), home))
                    self.assertEqual(
                        reason.splitlines()[0],
                        'Packleader: this question to the owner was not shown: "A way?"',
                    )
                    _reason_of(
                        _run(_ask(tmp, ["A way?", "C way?"]), home, now=1005.0)
                    )
                    found = json.loads(
                        _state(home).read_text(encoding="utf-8")
                    )
                    self.assertEqual(found["denied"], 2)

    def test_bl116_t6_wording_equals_the_stop_hook(self):
        ask_lines = guard_ask._reason("q").splitlines()
        stop_lines = nag._decide_reason("q").splitlines()
        self.assertEqual(ask_lines[1], stop_lines[1])
        self.assertEqual(ask_lines[2], stop_lines[2])
        self.assertIn("ask the same question again", ask_lines[3])

    def test_bl116_t7_ensure_ask_hook(self):
        self.assertEqual(rules.ASK_COMMAND, "pl guard-ask || exit 0")
        with _env():
            with temp_dir(prefix="pl-test-bl116-t7-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t7home-") as home:
                    self.assertEqual(rules.ensure_ask_hook(home), "skipped")
                    os.mkdir(os.path.join(home, ".claude"))
                    self.assertEqual(rules.ensure_guard_hook(home), "added")
                    self.assertEqual(rules.ensure_ask_hook(home), "added")
                    self.assertEqual(rules.ensure_ask_hook(home), "present")
                    settings = os.path.join(home, ".claude", "settings.json")
                    with open(settings, encoding="utf-8") as handle:
                        data = json.load(handle)
                    entries = data["hooks"]["PreToolUse"]
                    self.assertEqual(len(entries), 2)
                    self.assertEqual(entries[0]["matcher"], "Bash|PowerShell")
                    self.assertEqual(
                        entries[1],
                        {
                            "matcher": "AskUserQuestion",
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "pl guard-ask || exit 0",
                                    "timeout": 30,
                                }
                            ],
                        },
                    )

    def test_bl116_t8_cli_and_entry(self):
        with _env():
            with temp_dir(prefix="pl-test-bl116-t8-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t8home-") as home:
                    _project(tmp)
                    stdin_text = _payload(tmp)
                    with mock.patch(
                        "pathlib.Path.home", return_value=Path(home)
                    ):
                        with mock.patch.object(
                            sys, "stdin", io.StringIO(stdin_text)
                        ):
                            out = io.StringIO()
                            with contextlib.redirect_stdout(out):
                                code = cli.main(["guard-ask"])
                    self.assertEqual(code, 0)
                    lines = out.getvalue().strip().splitlines()
                    self.assertEqual(len(lines), 1)
                    payload = json.loads(lines[0])
                    self.assertEqual(
                        payload["hookSpecificOutput"]["permissionDecision"],
                        "deny",
                    )
            with temp_dir(prefix="pl-test-bl116-t8b-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t8bhome-") as home:
                    _project(tmp)
                    os.mkdir(os.path.join(home, ".claude"))
                    with mock.patch(
                        "pathlib.Path.home", return_value=Path(home)
                    ):
                        with mock.patch.object(
                            cli.install_check, "status", return_value="release"
                        ):
                            out, err = io.StringIO(), io.StringIO()
                            with contextlib.redirect_stdout(out):
                                with contextlib.redirect_stderr(err):
                                    code = cli.entry(["rules", "show"])
                    self.assertEqual(code, 0)
                    settings = os.path.join(home, ".claude", "settings.json")
                    with open(settings, encoding="utf-8") as handle:
                        data = json.load(handle)
                    entries = data["hooks"]["PreToolUse"]
                    self.assertEqual(len(entries), 2)
                    self.assertEqual(
                        entries[0]["hooks"][0]["command"],
                        "pl guard-sleep || exit 0",
                    )
                    self.assertEqual(
                        entries[1]["hooks"][0]["command"],
                        "pl guard-ask || exit 0",
                    )
                    err_text = err.getvalue()
                    self.assertLess(
                        err_text.index("refuses sleep of 60 s"),
                        err_text.index("refuses once a question to the owner"),
                    )
            with temp_dir(prefix="pl-test-bl116-t8c-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t8chome-") as home:
                    _project(tmp)
                    os.mkdir(os.path.join(home, ".claude"))
                    with mock.patch.dict(
                        os.environ, {"PACKLEADER_NO_HOOK": "1"}
                    ):
                        with mock.patch(
                            "pathlib.Path.home", return_value=Path(home)
                        ):
                            with mock.patch.object(
                                cli.install_check,
                                "status",
                                return_value="release",
                            ):
                                out, err = io.StringIO(), io.StringIO()
                                with contextlib.redirect_stdout(out):
                                    with contextlib.redirect_stderr(err):
                                        code = cli.entry(["rules", "show"])
                    self.assertEqual(code, 0)
                    self.assertFalse(
                        os.path.exists(
                            os.path.join(home, ".claude", "settings.json")
                        )
                    )

    def test_bl116_t9_health_lists_the_hook(self):
        with _env():
            with temp_dir(prefix="pl-test-bl116-t9-") as tmp:
                with temp_dir(prefix="pl-test-bl116-t9home-") as home:
                    missing = os.path.join(tmp, "missing")
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                    found = [
                        item
                        for item in data["findings"]
                        if item["id"] == "hook-ask"
                    ]
                    self.assertEqual(len(found), 1)
                    self.assertEqual(found[0]["level"], "warn")
                    self.assertIn(
                        "pl guard-ask || exit 0", found[0]["what"]
                    )
                    settings = os.path.join(home, ".claude", "settings.json")
                    os.mkdir(os.path.join(home, ".claude"))
                    with open(settings, "w", encoding="utf-8", newline="") as handle:
                        handle.write(_hooks())
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                    self.assertIn("hook-ask", data["ok"])
                    self.assertIn("hook-guard", data["ok"])
                    self.assertIn("hook-nag", data["ok"])
                    self.assertFalse(
                        any(
                            str(item["id"]).startswith("hook-")
                            for item in data["findings"]
                        )
                    )
                    partial = {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": rules.NAG_COMMAND,
                                            "timeout": 120,
                                        }
                                    ]
                                }
                            ],
                            "PreToolUse": [
                                {
                                    "matcher": "Bash|PowerShell",
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": rules.GUARD_COMMAND,
                                            "timeout": 30,
                                        }
                                    ],
                                }
                            ],
                        }
                    }
                    with open(settings, "w", encoding="utf-8", newline="") as handle:
                        handle.write(json.dumps(partial, indent=2) + "\n")
                    data = health.collect(
                        tmp, home=home, transcripts=missing, days=7
                    )
                    ids = [item["id"] for item in data["findings"]]
                    self.assertIn("hook-ask", ids)
                    self.assertNotIn("hook-guard", ids)


if __name__ == "__main__":
    unittest.main()
