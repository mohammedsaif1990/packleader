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
from . import policy as _policy

ASK_LIMIT = 2
ASK_WINDOW_S = 600
ASK_KEPT = 50
_SHOWN = 200
_SESSION_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")
_DECIDE_LINE = "Decide it yourself: take the option you would recommend, write one line `Decided: <what>, because <why>`, and carry on with the work."
_OWNER_LINE = "Ask the owner only for what is theirs: a push, merge, release, tag or deploy that `pl policy show` does not already allow; deleting or overwriting what you did not create; spending money; installing or downloading a tool; a secret or access you lack; every `stop_for` item. " + _policy.LEFTOVERS
_REST_LINE = "The other questions of that dialog are the owner's: ask those alone, without the ones above."
_AGAIN_LINE = "If this question is one of those, if the work cannot go on without the answer, or if the owner told you to ask first: finish every part that does not depend on the answer, then ask the same question again with the same wording; it is shown the second time."


def _split(tool_input):
    """Return the questions of an ask, and those of them that no owner word marks.

    A question is judged by itself, its header and its option labels. The
    option descriptions are left out: they are long, and a chance word in
    them would let every ask through.
    """
    questions = []
    yours = []
    items = tool_input.get("questions")
    if not isinstance(items, list):
        return questions, yours
    for item in items:
        if not isinstance(item, dict):
            continue
        question = item.get("question")
        if not isinstance(question, str) or question.strip() == "":
            continue
        questions.append(question.strip())
        texts = [question, item.get("header")]
        options = item.get("options")
        if isinstance(options, list):
            texts += [option.get("label") for option in options if isinstance(option, dict)]
        if not any(isinstance(text, str) and _nag._OWNER_RE.search(text) for text in texts):
            yours.append(question.strip())
    return questions, yours


def _key(question) -> str:
    return hashlib.sha256(question.encode("utf-8")).hexdigest()


def _cut(question) -> str:
    return question if len(question) <= _SHOWN else question[:_SHOWN] + "..."


def _reason(yours, mixed=False) -> str:
    lines = ['Packleader: this question to the owner was not shown: "%s"' % _cut(yours[0])]
    if mixed:
        lines += ['Also yours to decide: "%s"' % _cut(question) for question in yours[1:]]
    lines += [_DECIDE_LINE, _OWNER_LINE]
    if mixed:
        lines.append(_REST_LINE)
    lines.append(_AGAIN_LINE)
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
        questions, yours = _split(tool_input)
        if not yours or _nag._asked_for_choice(data.get("transcript_path")):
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
        keys = [_key(question) for question in yours]
        base = Path.home() if home is None else Path(home)
        state_path = base / ".packleader" / "ask" / (session_id + ".json")
        try:
            found = json.loads(state_path.read_bytes().decode("utf-8"))
        except (OSError, ValueError):
            found = None
        denied = 0
        refused = []
        if isinstance(found, dict):
            at = found.get("at")
            count = found.get("denied")
            kept = found.get("keys")
            if isinstance(kept, list):
                refused = [key for key in kept if isinstance(key, str)]
            if (
                isinstance(at, (int, float))
                and not isinstance(at, bool)
                and isinstance(count, int)
                and not isinstance(count, bool)
                and 0 <= now - at < ASK_WINDOW_S
            ):
                denied = count
        # A question refused once is shown when asked again, however much later:
        # the refusal said so. Only the count of refusals runs out.
        if all(key in refused for key in keys) or denied >= ASK_LIMIT:
            left = [key for key in refused if key not in keys]
            try:
                if left:
                    state_path.write_text(
                        json.dumps({"keys": left, "denied": 0, "at": now}),
                        encoding="utf-8",
                    )
                else:
                    state_path.unlink()
            except OSError:
                pass
            return 0
        refused += [key for key in keys if key not in refused]
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps(
                    {"keys": refused[-ASK_KEPT:], "denied": denied + 1, "at": now}
                ),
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
                        "permissionDecisionReason": _reason(yours, len(yours) < len(questions)),
                    }
                }
            )
            + "\n"
        )
        return 0
    except Exception:
        return 0
