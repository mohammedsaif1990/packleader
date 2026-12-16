"""`pl guard-ask`: a Claude Code PreToolUse hook for the ask-the-user dialog (BL-116)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from . import nag as _nag

ASK_LIMIT = 2
ASK_WINDOW_S = 600
_SHOWN = 200
_SESSION_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")
_DECIDE_LINE = "Decide it yourself: take the option you would recommend, write one line `Decided: <what>, because <why>`, and carry on with the work."
_OWNER_LINE = "Ask the owner only for what is theirs: a push, merge, release, tag or deploy that `pl policy show` does not already allow; deleting or overwriting what you did not create; spending money; installing or downloading a tool; a secret or access you lack; every `stop_for` item."
_AGAIN_LINE = "If this question is one of those, if the work cannot go on without the answer, or if the owner told you to ask first: finish every part that does not depend on the answer, then ask the same question again with the same wording; it is shown the second time."


def _texts(tool_input):
    """Return the questions of an ask, and the short texts that name its subject.

    The short texts are each question, its header and its option labels. The
    option descriptions are left out: they are long, and a chance word in
    them would let every ask through.
    """
    questions = []
    texts = []
    items = tool_input.get("questions")
    if not isinstance(items, list):
        return questions, texts
    for item in items:
        if not isinstance(item, dict):
            continue
        question = item.get("question")
        if isinstance(question, str) and question.strip() != "":
            questions.append(question.strip())
            texts.append(question)
        header = item.get("header")
        if isinstance(header, str):
            texts.append(header)
        options = item.get("options")
        if not isinstance(options, list):
            continue
        for option in options:
            if isinstance(option, dict) and isinstance(option.get("label"), str):
                texts.append(option["label"])
    return questions, texts


def _reason(question) -> str:
    shown = question
    if len(shown) > _SHOWN:
        shown = shown[:_SHOWN] + "..."
    lines = [
        'Packleader: this question to the owner was not shown: "%s"' % shown,
        _DECIDE_LINE,
        _OWNER_LINE,
        _AGAIN_LINE,
    ]
    return "\n".join(lines)


def run(stream, home=None, out=None, now=None) -> int:
    """Run the PreToolUse hook; print nothing or one deny line, always return 0.

    Never raises: any exception, bad or empty stdin, or stdin that is not a
    JSON object means no output, and the dialog is shown. `home` overrides
    `Path.home()` for the state file and `now` the clock (tests); `out`
    defaults to `sys.stdout`.
    """
    if out is None:
        out = sys.stdout
    try:
        data = json.loads(stream.read())
        if not isinstance(data, dict):
            return 0
        if os.environ.get("PACKLEADER_NO_DECIDE") == "1":
            return 0
        if data.get("tool_name") != "AskUserQuestion":
            return 0
        tool_input = data.get("tool_input")
        if not isinstance(tool_input, dict):
            return 0
        questions, texts = _texts(tool_input)
        if not questions:
            return 0
        if any(_nag._OWNER_RE.search(text) for text in texts):
            return 0
        cwd = data.get("cwd")
        if isinstance(cwd, str) and cwd != "":
            root = cwd
        else:
            root = os.getcwd()
        backlog_path = os.environ.get("PACKLEADER_BACKLOG") or os.path.join(
            root, "BACKLOG.md"
        )
        if not (
            os.path.exists(backlog_path)
            or os.path.isfile(os.path.join(root, ".packleader", "product.toml"))
        ):
            return 0
        session_id = data.get("session_id")
        if (
            not isinstance(session_id, str)
            or _SESSION_RE.fullmatch(session_id) is None
        ):
            return 0
        if now is None:
            now = time.time()
        key = hashlib.sha256("\n".join(questions).encode("utf-8")).hexdigest()
        base = Path.home() if home is None else Path(home)
        state_path = base / ".packleader" / "ask" / (session_id + ".json")
        try:
            found = json.loads(state_path.read_bytes().decode("utf-8"))
        except (OSError, ValueError):
            found = None
        denied = 0
        last_key = None
        if isinstance(found, dict):
            at = found.get("at")
            count = found.get("denied")
            if (
                isinstance(at, (int, float))
                and not isinstance(at, bool)
                and isinstance(count, int)
                and not isinstance(count, bool)
                and 0 <= now - at < ASK_WINDOW_S
            ):
                denied = count
                last_key = found.get("key")
        if last_key == key or denied >= ASK_LIMIT:
            try:
                state_path.unlink()
            except OSError:
                pass
            return 0
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps({"key": key, "denied": denied + 1, "at": now}),
                encoding="utf-8",
            )
        except OSError:
            return 0
        out.write(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": _reason(questions[0]),
                    }
                }
            )
            + "\n"
        )
        return 0
    except Exception:
        return 0
