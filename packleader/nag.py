"""`pl nag`: a Claude Code Stop hook pointing idle sessions at the backlog (BL-38)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import blocks, config, nag_model, offer, policy, status


NAG_LIMIT = 2
# Send-backs in a row that the model may make although the session used no tool after the one before.
IDLE_LIMIT = 2
BUSY_MAX_S = 6 * 3600
_QUESTION_MARKS = ("?", "\u061f", "\uff1f")
_QUESTION_TRAIL = "*_`\"')]> \t"
_QUESTION_TAIL = 2
_QUESTION_SHOWN = 200
_FOOTER_RE = re.compile(r"^\W*(?:Done|Ongoing|Left)" + blocks.LABEL_END, re.IGNORECASE)
_FOOTER_LINE_RE = re.compile(_FOOTER_RE.pattern, re.IGNORECASE | re.MULTILINE)
# A title of a footer block, alone on its line; the list items under it belong to the footer.
_TITLE_RE = re.compile(r"^\W*(?:Done|Ongoing|Left|Decided)" + blocks.LABEL_END + r"\W*$", re.IGNORECASE)
_STOPPED = "Successfully stopped task"
_TASK_MARKS = (b"backgroundTaskId", b"async_launched", b"<task-id>", _STOPPED.encode("ascii"))
_SHORT_LINE = 4096
_OLD_RUN = 100
_BLOCK = 4 * 1024 * 1024
_BACK_MAX = 256 * 1024 * 1024
_TOLD = b"Packleader: your reply "
_TOLD_RE = re.compile(r"Packleader: your reply (?:asks the owner something|ends by asking the owner)")
_FEEDBACK = "Stop hook feedback"
_KEEP_GOING = "\n".join(
    [
        "Packleader: before you stop, check three things and act on them.",
        "1. Are you waiting on the owner for something you can settle yourself? Settle it: take the option you would"
        " recommend and write `Decided: <what>, because <why>`. " + policy.LEFTOVERS,
        "2. Is there other work you can do now: an open backlog item or board card, something under Left (mine),"
        " a check not run yet? Start it.",
        "3. Should you really stop? Only when every open item waits on the owner or on running work, or the owner"
        " told you to: then say that in one line above your footer, use no tool, and stop.",
    ]
)
_FOOTER_REASON = (
    "Packleader: your reply has no footer. End it with titled bullet lists in this order: each title alone on its"
    " line, one item per bullet, a block with nothing in it left out: **Left (needs you):**, **Left (mine):**,"
    " **Ongoing:**, **Done:**, **Decided:** (what, and why). Do not repeat the reply; send only the footer, with"
    " nothing above it but a line asked for here."
)
# The owner asked to be offered the choice, so a closing question is wanted (BL-206).
_CHOICE_RE = re.compile(
    r"\blet me (?:choose|chose|pick|decide)\b|\b(?:show|give) me (?:some |the |a few |\d+ |two |three )?(?:options|choices)\b",
    re.IGNORECASE,
)
_ALL_WAIT_RE = re.compile(
    r"(?<!not )\b(?:every|all|each)\b[^.\n]{0,40}\bopen\b[^.\n]{0,80}\b(?:depend|wait)"
    r"|\bnothing (?:else |more )?can (?:start|run|go on|be done) (?:until|before)\b",
    re.IGNORECASE,
)
# The footer of a session that waits: running work, an owner item, and no other Left block (BL-214).
_LEFT_RE = re.compile(r"^\W*Left" + blocks.LABEL_END, re.IGNORECASE | re.MULTILINE)
_NEEDS_RE = re.compile(r"^\W*Left\W*\(needs you[^()\n]*\)\W*:", re.IGNORECASE | re.MULTILINE)
_ONGOING_RE = re.compile(r"^\W*Ongoing" + blocks.LABEL_END, re.IGNORECASE | re.MULTILINE)
_LIST_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
# The id a backlog item starts with, as BL-12 (BL-237).
_ITEM_ID_RE = re.compile(r"\W*([A-Z][A-Za-z0-9]*-\d+)\b")
# Several ids written as one: "BL-12 to BL-14", "BL-12-14", "BL-12..14", or "BL-12/13" (BL-269).
_ID_RANGE_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9]*-)(\d+)(?:\s+(?:to|through|until)\s+|\s*(?:\.{2,3}|[\u2013\u2014\u2026])\s*|\s+-\s+(?=[A-Z])|-)(?:\1)?(\d+)\b"
)
_ID_SLASH_RE = re.compile(r"\b([A-Z][A-Za-z0-9]*-)\d+((?:/\d+)+)\b")
_ID_RANGE_MAX = 50
_ASK_RE = re.compile(
    r"\b(?:let me know|tell me which|your call|up to you|go-ahead|your go|your approval)\b"
    r"|(?:^\W*|[.!?:;,]\W+|\bplease )tell me (?:if|whether|what|how)\b",
    re.IGNORECASE,
)
_DECIDED_RE = re.compile(r"^\W*Decided" + blocks.LABEL_END, re.IGNORECASE)
_ASKED_RE = re.compile("[%s](?:\\W|$)" % "".join(_QUESTION_MARKS))
_OWNER_RE = re.compile(
    r"\b(?:push|merg|releas|tag|deploy|publish|delet|remov|overwrit|drop|force|install"
    r"|download|upgrad|pay|paid\b|buy|purchas|cost|spend|password|token|secret|credential"
    r"|(?:your|api)[ -](?:\w+[ -]){0,2}keys?\b"
    r"|access|log ?in|schema|database|migrat|send)",
    re.IGNORECASE,
)


def _notice_text(content):
    if isinstance(content, str):
        return content
    elif isinstance(content, list):
        parts = []
        for block in content:
            if (
                isinstance(block, dict)
                and block.get("type") == "text"
            ):
                block_text = block.get("text")
                if isinstance(block_text, str):
                    parts.append(block_text)
        return "".join(parts)
    else:
        return None


def _moment(stamp) -> float | None:
    """The time stamp of a transcript record in seconds, or None."""
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.timestamp()
    except Exception:
        return None


def _pending_tasks(transcript_path, now=None) -> int:
    """Count the background tasks started in the last BUSY_MAX_S seconds that have not ended.

    The transcript is read from its end. A record may be a little out of time order,
    so reading stops only after _OLD_RUN records in a row that are older than that.
    """
    try:
        if now is None:
            now = time.time()
        cutoff = now - BUSY_MAX_S
        launched: dict = {}
        finished: set = set()
        old = 0
        with contextlib.closing(_lines_back(transcript_path)) as lines:
            for line in lines:
                if len(line) < _SHORT_LINE and b'"timestamp"' in line:
                    moment = _moment(_record(line).get("timestamp"))
                    if moment is not None:
                        old = old + 1 if moment < cutoff else 0
                        if old >= _OLD_RUN:
                            break
                if not any(mark in line for mark in _TASK_MARKS):
                    continue
                record = _record(line)
                record_type = record.get("type")
                if record_type == "attachment":
                    attachment = record.get("attachment")
                    if not isinstance(attachment, dict):
                        continue
                    if attachment.get("type") != "queued_command":
                        continue
                    text = _notice_text(attachment.get("prompt"))
                    if text is None:
                        continue
                    for match in re.finditer(
                        r"<task-id>([A-Za-z0-9_-]{1,100})</task-id>", text
                    ):
                        finished.add(match.group(1))
                    continue
                if record_type == "queue-operation":
                    if record.get("operation") != "enqueue":
                        continue
                    content = record.get("content")
                    if not isinstance(content, str):
                        continue
                    for match in re.finditer(
                        r"<task-id>([A-Za-z0-9_-]{1,100})</task-id>", content
                    ):
                        finished.add(match.group(1))
                    continue
                if record_type != "user":
                    continue
                if "toolUseResult" in record:
                    tool_result = record["toolUseResult"]
                    if not isinstance(tool_result, dict):
                        continue
                    if str(tool_result.get("message")).startswith(_STOPPED):
                        finished.add(str(tool_result.get("task_id")))
                        continue
                    task_id = None
                    background_id = tool_result.get("backgroundTaskId")
                    if isinstance(background_id, str) and background_id != "":
                        task_id = background_id
                    else:
                        if (
                            tool_result.get("isAsync") is True
                            and tool_result.get("status") == "async_launched"
                        ):
                            agent_id = tool_result.get("agentId")
                            if isinstance(agent_id, str) and agent_id != "":
                                task_id = agent_id
                    if task_id is None:
                        continue
                    launch_time = _moment(record.get("timestamp"))
                    if launch_time is None:
                        continue
                    launched.setdefault(task_id, launch_time)
                else:
                    message = record.get("message")
                    if not isinstance(message, dict):
                        continue
                    text = _notice_text(message.get("content"))
                    if text is None:
                        continue
                    for match in re.finditer(
                        r"<task-id>([A-Za-z0-9_-]{1,100})</task-id>", text
                    ):
                        finished.add(match.group(1))
        count = 0
        for task_id, launch_time in launched.items():
            if task_id not in finished and launch_time >= cutoff:
                count += 1
        return count
    except Exception:
        return 0


def _reason(backlog_path, items, stalled=()) -> str:
    if stalled:
        lines = [
            "Packleader: a job looks stalled and the backlog has open items"
            " (%s)." % backlog_path
        ]
        for job_id, quiet_min in stalled:
            lines.append(
                "Stalled job %s: no output for %d min. Is its process alive?"
                " Did its .rc or .done file appear? Read its .out, then carry"
                " on instead of waiting for a notice." % (job_id, quiet_min)
            )
    else:
        lines = [
            "Packleader: no job or background task is running and the backlog"
            " has open items (%s)." % backlog_path
        ]
    for item in items:
        lines.append("- %s" % item)
    lines.append(
        "If a job you started has not reported for 10 minutes, read its .rc, .done and .out files before anything else; a completion notice may never come."
    )
    lines.append(
        "Take the next item you can do without the owner. If every open item"
        " waits on the owner, say so in one line and stop."
    )
    return "\n".join(lines)


def _parallel_reason(backlog_path, items) -> str:
    lines = [
        "Packleader: a job or background task is running and the backlog has open items"
        " (%s)." % backlog_path
    ]
    lines.append(
        "Do not wait on it: start the next item that does not depend on the running work (other files, another worktree) now, in parallel:"
    )
    for item in items:
        lines.append("- %s" % item)
    lines.append(
        "Make sure a watcher for the running work exists (run_in_background, pl wait or pl waitfor) so its notice wakes you."
    )
    lines.append(
        "If every open item depends on the running work or waits on the owner, say so in one line and stop."
    )
    return "\n".join(lines)


def _lines_back(path):
    """The lines of a file as bytes, last line first, read in blocks from the end."""
    with open(path, "rb") as handle:
        pos = handle.seek(0, os.SEEK_END)
        rest = b""
        while pos > 0:
            size = min(_BLOCK, pos)
            pos -= size
            handle.seek(pos)
            parts = (handle.read(size) + rest).split(b"\n")
            rest = parts[0]
            yield from reversed(parts[1:])
        yield rest


def _record(line) -> dict:
    """The transcript record on this line, or {} when the line holds none."""
    try:
        record = json.loads(line.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def _reply_text(record) -> str:
    """The text of an assistant record, or ""."""
    message = record.get("message")
    if record.get("type") != "assistant" or not isinstance(message, dict):
        return ""
    return _notice_text(message.get("content")) or ""


def _is_told(record) -> bool:
    """True for the record of a question that this hook sent back."""
    message = record.get("message")
    if record.get("isMeta") is not True or not isinstance(message, dict):
        return False
    return _TOLD_RE.search(_notice_text(message.get("content")) or "") is not None


def _owner_wrote(record) -> bool:
    """True for a transcript record that holds a message typed by the owner."""
    if record.get("type") == "attachment":
        record = record.get("attachment")
        if not isinstance(record, dict) or record.get("type") != "queued_command":
            return False
    elif record.get("type") != "user":
        return False
    origin = record.get("origin")
    return isinstance(origin, dict) and origin.get("kind") == "human"


def _asked_for_choice(transcript_path) -> bool:
    """True when the owner's last message asks to be offered a choice."""
    if not isinstance(transcript_path, str) or transcript_path == "":
        return False
    try:
        seen = 0
        with contextlib.closing(_lines_back(transcript_path)) as lines:
            for line in lines:
                seen += len(line)
                if seen > _BACK_MAX:
                    break
                if b'"human"' not in line:
                    continue
                record = _record(line)
                if not _owner_wrote(record):
                    continue
                if record.get("type") == "attachment":
                    content = record["attachment"].get("prompt")
                else:
                    content = (record.get("message") or {}).get("content")
                return _CHOICE_RE.search(_notice_text(content) or "") is not None
    except Exception:
        return False
    return False


def _used_tool(record) -> bool:
    """True for an assistant record of the session itself that calls a tool."""
    message = record.get("message")
    if record.get("type") != "assistant" or record.get("isSidechain") is True or not isinstance(message, dict):
        return False
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "tool_use" for block in content
    )


def _is_feedback(record) -> bool:
    """True for the record of a reply that a Stop hook sent back."""
    message = record.get("message")
    if record.get("isMeta") is not True or not isinstance(message, dict):
        return False
    return (_notice_text(message.get("content")) or "").startswith(_FEEDBACK)


def _since(transcript_path) -> tuple[bool, int] | None:
    """(worked, idle) for the stretch of the transcript that ends now.

    worked: a tool was used after the later of the last send-back and the
    owner's last message. idle: the send-backs since the last tool use or owner
    message, so 0 when worked. None when this hook must not keep the session
    going: the transcript cannot be read, or the session runs headless
    (`claude -p`).
    """
    if not isinstance(transcript_path, str) or transcript_path == "":
        return None
    try:
        seen = 0
        idle = 0
        entry = None
        with contextlib.closing(_lines_back(transcript_path)) as lines:
            for line in lines:
                seen += len(line)
                if seen > _BACK_MAX:
                    break
                if entry is None and b'"entrypoint"' in line:
                    entry = _record(line).get("entrypoint")
                    if str(entry).startswith("sdk"):
                        return None
                if b'"tool_use"' not in line and b'"human"' not in line and _FEEDBACK.encode() not in line:
                    continue
                record = _record(line)
                if _used_tool(record):
                    return (idle == 0, idle)
                if _is_feedback(record):
                    idle += 1
                elif _owner_wrote(record):
                    break
        return (False, idle)
    except Exception:
        return None


def _questions(text) -> list:
    """The word sets of the lines of a reply that end with a question mark."""
    found = []
    for raw in text.splitlines():
        if raw.strip().rstrip(_QUESTION_TRAIL).endswith(_QUESTION_MARKS):
            words = set(re.findall(r"\w{4,}", raw.lower()))
            if words:
                found.append(words)
    return found


def _needs(text) -> list:
    """The word sets of the list lines under a Left (needs you) title."""
    found = []
    inside = False
    for raw in text.splitlines():
        line = raw.strip()
        if _LIST_RE.match(line):
            words = set(re.findall(r"\w{4,}", line.lower()))
            if inside and words:
                found.append(words)
        elif line:
            inside = _NEEDS_RE.match(line) is not None
    return found


def _asks(text) -> list:
    """The word sets of the question lines and of the Left (needs you) lines."""
    return _questions(text) + _needs(text)


def _only_listed(transcript_path, reply) -> bool:
    """True when a question was sent back and all this reply asks is Left (needs you) lines an earlier reply held."""
    if not isinstance(reply, str) or not _needs(reply):
        return False
    # Every line of the text is read, not only the last ones.
    if any(asks for _line, asks, _asked in _question_tail(reply, len(reply))):
        return False
    return _already_told(transcript_path, reply, _asks)


def _already_told(transcript_path, reply, asks=_questions) -> bool:
    """True when a question was sent back since the owner last wrote and this reply asks nothing new.

    A question is new when no single earlier question of the same stretch holds
    at least half of its words. False when the transcript cannot be read or
    names no message of the owner in its last _BACK_MAX bytes.
    """
    if not isinstance(reply, str) or not isinstance(transcript_path, str):
        return False
    try:
        told = False
        owner = False
        texts: list = []
        seen = 0
        for line in _lines_back(transcript_path):
            seen += len(line)
            if seen > _BACK_MAX:
                break
            if b'"human"' in line and _owner_wrote(_record(line)):
                owner = True
                break
            if _TOLD in line and _is_told(_record(line)):
                told = True
            elif b'"assistant"' in line and b'"text"' in line:
                text = _reply_text(_record(line))
                if text:
                    texts.append(text)
        if not owner or not told:
            return False
        if texts and texts[0].strip() == reply.strip():
            texts.pop(0)
        earlier = [words for text in texts for words in asks(text)]
        return all(
            any(2 * len(words & old) >= len(words) for old in earlier)
            for words in asks(reply)
        )
    except Exception:
        return False


def _extra_stops(root) -> list:
    """The project's own owner items: `[policy] extra_stop_for` in product.toml."""
    try:
        loaded = config.load(root)
        if loaded.errors:
            return []
        return [
            item
            for item in policy.effective(loaded.data)["stop_for"]
            if item not in policy.STOP_FOR
        ]
    except Exception:
        return []


def _names_item(line, item) -> bool:
    """True when the line holds every longer word of an owner item, whatever its ending."""
    stems = [word[:5] for word in re.findall(r"\w{4,}", item.lower())]
    words = re.findall(r"\w{4,}", line.lower())
    return bool(stems) and all(
        any(word.startswith(stem) for word in words) for stem in stems
    )


def _auto_flags(root) -> tuple[bool, bool]:
    try:
        loaded = config.load(root)
        if loaded.errors:
            return (False, False)
        p = policy.effective(loaded.data, policy.user_auto_merge())
        return (bool(p["auto_merge_when_clean"]), bool(p["auto_push_when_clean"]))
    except Exception:
        return (False, False)


def _owner_line(line, merge_ok=False, push_ok=False) -> bool:
    for match in _OWNER_RE.finditer(line):
        word = match.group(0).lower()
        if word.startswith("merg") and merge_ok:
            continue
        if word.startswith("push") and push_ok:
            continue
        return True
    return False


def _open_question(text, merge_ok=False, push_ok=False, extra=()) -> str:
    """Return the line near the end of a reply that asks the owner what to do, or "".

    A question about an owner item (a push, a delete, a cost, a secret ...) is
    the owner's to answer and returns "", and so does any question beside it. A
    line that states a decision asks only when it ends with a question mark.
    """
    tail = _question_tail(text)
    asking = [line for line, asks, _asked in tail if asks]
    if not asking or _asks_owner_item(tail, merge_ok, push_ok, extra):
        return ""
    return asking[-1]


def _asks_owner_item(tail, merge_ok=False, push_ok=False, extra=()) -> bool:
    """True when a line of the tail asks about an item that is the owner's to answer."""
    return any(
        _owner_line(line, merge_ok, push_ok) or any(_names_item(line, item) for item in extra)
        for line, _asks, asked in tail
        if asked
    )


def _question_tail(text, count=_QUESTION_TAIL) -> list:
    """The last lines of a reply that may ask, without code and footer: (line, asks, asked)."""
    if not isinstance(text, str):
        return []
    kept = []
    fenced = False
    footer = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```") or line.startswith("~~~"):
            fenced = not fenced
            continue
        if fenced or line == "":
            continue
        if _TITLE_RE.match(line):
            footer = True
            continue
        if footer and _LIST_RE.match(line):
            continue
        footer = False
        if _FOOTER_RE.match(line):
            continue
        asks = line.rstrip(_QUESTION_TRAIL).endswith(_QUESTION_MARKS)
        asked = asks or _ASKED_RE.search(line) is not None
        if _LIST_RE.match(line):
            if not asked:
                continue
        elif _DECIDED_RE.match(line) is None and _ASK_RE.search(line):
            asks = asked = True
        kept.append((line, asks, asked))
    return kept[-count:]


def footer_gap(text) -> list:
    """Return ["Done", "Left"] for a reply that has no footer, else [].

    A block with nothing in it is left out, so one line that starts with Done,
    Ongoing or Left is a footer. A remark in brackets may stand before the
    colon. A reply without a word (a scheduled check that answers "-") needs no
    footer.
    """
    if re.search(r"\w", text) is None or _FOOTER_LINE_RE.search(text) is not None:
        return []
    return ["Done", "Left"]


def _waits_on_owner(text) -> bool:
    """True when the footer lists running work and an owner item, and nothing else that is left."""
    left = len(_LEFT_RE.findall(text))
    return left > 0 and left == len(_NEEDS_RE.findall(text)) and _ONGOING_RE.search(text) is not None


def _under_way(message) -> str:
    """The text of the reply's Ongoing blocks: each title line and the list under it."""
    taken: list = []
    inside = listed = False
    for line in message.splitlines():
        if _ONGOING_RE.match(line):
            inside, listed = True, False
            taken.append(line)
        elif inside and line.strip() and (line[0].isspace() or _LIST_RE.match(line)):
            listed = True
            taken.append(line)
        elif line.strip() or listed:
            inside = False
    return "\n".join(taken)


def _spelled_out(text) -> str:
    """The text without bold and code marks, and with every id of a range or a slash list added at its end."""
    text = text.replace("*", "").replace("`", "")
    more = []
    for prefix, first, last in _ID_RANGE_RE.findall(text):
        if int(first) < int(last) <= int(first) + _ID_RANGE_MAX:
            more += ["%s%d" % (prefix, number) for number in range(int(first), int(last) + 1)]
    for prefix, rest in _ID_SLASH_RE.findall(text):
        more += [prefix + number for number in rest[1:].split("/")]
    return "\n".join([text] + more)


def _not_under_way(items, message) -> list:
    """The open items whose id the reply does not list under Ongoing."""
    busy = _spelled_out(_under_way(message))
    kept = []
    for item in items:
        found = _ITEM_ID_RE.match(item)
        if found is None or not re.search(r"\b%s\b" % found.group(1), busy):
            kept.append(item)
    return kept


def _decide_reason(question) -> str:
    shown = question
    if len(shown) > _QUESTION_SHOWN:
        shown = shown[:_QUESTION_SHOWN] + "..."
    lines = [
        'Packleader: your reply ends by asking the owner: "%s"' % shown,
        "Decide it yourself: take the option you would recommend, write one line `Decided: <what>, because <why>`, and carry on with the work.",
        "Ask the owner only for what is theirs: a push, merge, release, tag or deploy that `pl policy show` does not already allow; deleting or overwriting what you did not create; spending money; installing or downloading a tool; a secret or access you lack; every `stop_for` item. " + policy.LEFTOVERS,
        "If this question is one of those, if the work cannot go on without the answer, or if the owner told you to ask first: finish every part that does not depend on the answer, then ask it once more as the last paragraph of your reply and stop.",
        "If it was not a question to the owner and nothing is left to do, say so in one line and stop.",
    ]
    return "\n".join(lines)


def _score(p, bar) -> str:
    """The yes/no model's score in plain words: what it is out of, and the bar it passed."""
    return "%s scores this %.2f on 0 to 1; %.2f or more sends a reply back" % (nag_model.MODEL, p, bar)


def _model_reason(p) -> str:
    return "\n".join(
        [
            "Packleader: your reply asks the owner something you can decide yourself (%s)." % _score(p, nag_model.THRESHOLD)
        ]
        + _decide_reason("").splitlines()[1:]
    )


def _work_reason(p) -> str:
    return "\n".join(
        ["Packleader: your reply leaves work you can do now (%s). Do it now." % _score(p, nag_model.WORK_THRESHOLD)]
        + _KEEP_GOING.split("\n")[1:]
    )


def _block_reason(kind, line) -> str:
    shown = line
    if len(shown) > _QUESTION_SHOWN:
        shown = shown[:_QUESTION_SHOWN] + "..."
    lines = [
        'Packleader: your Left: line hands a %s block to the owner: "%s"' % (kind, shown),
        'A %s block is not the owner\'s to fix. Write this sentence instead: "%s"' % (kind, blocks.SENTENCES[kind]),
        "Then start its probe in the background (`pl waitfor --probe %s --timeout 60`), carry on with the work that does not need it, and send only the corrected ending." % blocks.PROBES[kind],
    ]
    return "\n".join(lines)


def _session_id(data) -> str | None:
    """The hook input's session id, or None when it is missing or not safe as a file name."""
    found = data.get("session_id")
    if isinstance(found, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", found):
        return found
    return None


def _log_model(home, root, p, detail, sent_back, session_id) -> None:
    """Log one nag model decision (BL-163) with its session and the cause of an error (BL-193); never raises."""
    try:
        nag_model.log_decision(
            home,
            {
                "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "root": os.path.normcase(os.path.abspath(root)),
                "session": session_id,
                "p": p,
                "p_work": detail.get("work"),
                "reason": detail.get("reason", "unknown"),
                "cause": detail.get("cause"),
                "ms": detail.get("ms"),
                "sent_back": sent_back,
            },
        )
    except Exception:
        pass


def _run_block(stream, home=None, out=None) -> int:
    """Run the Stop hook; print nothing or one block line, always return 0.

    Never raises: any exception, bad or empty stdin, or stdin that is not
    a JSON object means no block. `home` overrides `Path.home()` for the
    cap state file (tests); `out` defaults to `sys.stdout`.
    """
    if out is None:
        out = sys.stdout
    try:
        data = json.loads(stream.read())
        if not isinstance(data, dict):
            return 0
        if os.environ.get("PACKLEADER_NO_NAG") == "1":
            return 0
        since = None
        if os.environ.get("PACKLEADER_NO_KEEP_GOING") != "1":
            since = _since(data.get("transcript_path"))
        worked, idle = since or (False, 0)
        # This stop answered a send-back and used no tool: only the model may send it back again.
        answered = data.get("stop_hook_active") is True and not worked
        if answered and (since is None or idle >= IDLE_LIMIT):
            return 0
        cwd = data.get("cwd")
        if isinstance(cwd, str) and cwd != "":
            root = cwd
        else:
            root = os.getcwd()
        backlog_env = os.environ.get("PACKLEADER_BACKLOG")
        if backlog_env:
            backlog_path = backlog_env
        else:
            backlog_path = os.path.join(root, "BACKLOG.md")
        message = data.get("last_assistant_message")
        if (
            isinstance(message, str)
            and re.search(r"\w", message) is None
            and _pending_tasks(data.get("transcript_path")) > 0
        ):
            return 0  # a reply without a word while work runs: the answer to a check (BL-240)
        more = ""
        if worked and (
            os.path.exists(backlog_path)
            or os.path.isfile(os.path.join(root, ".packleader", "product.toml"))
        ):
            more = _KEEP_GOING

        def _send(reason):
            text = reason if not more or reason == more else reason + "\n" + more
            out.write(json.dumps({"decision": "block", "reason": text}) + "\n")
            return 0

        no_work = False  # the model read the reply and found nothing the session could start
        if os.environ.get("PACKLEADER_NO_DECIDE") != "1" and (
            os.path.exists(backlog_path)
            or os.path.isfile(os.path.join(root, ".packleader", "product.toml"))
        ):
            message = data.get("last_assistant_message")
            transcript_path = data.get("transcript_path")
            model_on = nag_model.enabled(root)
            if answered and not model_on:
                return 0
            # A question sent back once is not asked about again until the session has worked.
            told = _already_told(transcript_path, message) and (
                not worked or bool(_questions(message or "")) or _only_listed(transcript_path, message)
            )
            if model_on or not told:
                merge_ok, push_ok = _auto_flags(root)
                p = None
                detail: dict = {}
                if model_on:
                    p = nag_model.ask(message, root, merge_ok, push_ok, detail=detail)
                reason = ""
                if p is not None:
                    p_work = detail.get("work")
                    no_work = p_work is not None and p_work < nag_model.WORK_THRESHOLD
                    waits = _waits_on_owner(message) and _pending_tasks(transcript_path) > 0
                    # While such a session waits, only a question the word list also reads as its own is sent back.
                    if (
                        not told
                        and p >= nag_model.THRESHOLD
                        and not _asked_for_choice(transcript_path)
                        and not _asks_owner_item(_question_tail(message), merge_ok, push_ok, _extra_stops(root))
                        and not (waits and _open_question(message, merge_ok, push_ok, _extra_stops(root)) == "")
                    ):
                        reason = _model_reason(p)
                    elif (
                        since is not None
                        and p_work is not None
                        and p_work >= nag_model.WORK_THRESHOLD
                        and not waits
                        and not (_ALL_WAIT_RE.search(message) and _pending_tasks(transcript_path) > 0)
                    ):
                        reason = _work_reason(p_work)
                elif not told and not answered:
                    question = _open_question(message, merge_ok, push_ok, _extra_stops(root))
                    if question != "" and not _asked_for_choice(transcript_path):
                        reason = _decide_reason(question)
                if model_on:
                    _log_model(home, root, p, detail, reason != "", _session_id(data))
                if reason:
                    out.write(json.dumps({"decision": "block", "reason": reason}) + "\n")
                    return 0
        if answered:
            return 0
        message = data.get("last_assistant_message")
        if (
            os.environ.get("PACKLEADER_NO_FOOTER") != "1"
            and (
                os.path.exists(backlog_path)
                or os.path.isfile(os.path.join(root, ".packleader", "product.toml"))
            )
            and isinstance(message, str)
            and footer_gap(message)
        ):
            return _send(_FOOTER_REASON)
        if (
            os.environ.get("PACKLEADER_NO_BLOCK_CHECK") != "1"
            and (
                os.path.exists(backlog_path)
                or os.path.isfile(os.path.join(root, ".packleader", "product.toml"))
            )
            and isinstance(message, str)
        ):
            kind, line = blocks.handoff(message, owner=_owner_line)
            if kind != "":
                return _send(_block_reason(kind, line))
        left = []
        if os.path.exists(backlog_path):
            left = status.read_left(backlog_path, by_priority=True)
            if left and left[0].startswith("left: cannot read"):
                left = []
        if not left and not more:
            return 0
        try:
            has_jobs = (Path(root) / ".packleader" / "jobs").is_dir()
        except OSError:
            has_jobs = False
        running = False
        stalled: list = []
        if has_jobs:
            collected = status.collect(root, peek=True)
            ongoing = collected.get("ongoing")
            stalled = [
                (item["id"], item["quiet_min"])
                for item in (ongoing or [])
                if item.get("stalled")
            ]
            if ongoing and len(stalled) != len(ongoing):
                running = True
        transcript_path = data.get("transcript_path")
        if isinstance(transcript_path, str) and transcript_path != "":
            if _pending_tasks(transcript_path) > 0:
                running = True
        if running and os.environ.get("PACKLEADER_NO_PARALLEL_NAG") == "1":
            return 0
        if running and isinstance(message, str) and _ALL_WAIT_RE.search(message):
            return 0
        if running and isinstance(message, str):
            left = _not_under_way(left, message)
        if running and no_work:
            more = ""  # nothing to start while the work runs: no three things, no fresh count
        if not left:
            if not more or (running and isinstance(message, str) and _waits_on_owner(message)):
                return 0
            return _send(more)
        session_id = _session_id(data)
        if session_id is None:
            return _send(more) if more else 0
        key = hashlib.sha256((("parallel\n" if running else "") + "\n".join(left)).encode("utf-8")).hexdigest()
        base = Path.home() if home is None else Path(home)
        state_path = base / ".packleader" / "nag" / (session_id + ".json")
        stored = None
        try:
            raw = state_path.read_bytes()
        except OSError:
            raw = None
        if raw is not None:
            try:
                found = json.loads(raw.decode("utf-8"))
            except ValueError:
                found = None
            if (
                isinstance(found, dict)
                and found.get("key") == key
                and isinstance(found.get("count"), int)
                and not isinstance(found.get("count"), bool)
            ):
                stored = found["count"]
        if stored is not None and stored >= NAG_LIMIT:
            if not more:
                return 0
            stored = None
        count = stored + 1 if stored is not None else 1
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps({"key": key, "count": count}), encoding="utf-8"
            )
        except OSError:
            pass
        return _send(_parallel_reason(backlog_path, left) if running else _reason(backlog_path, left, stalled))
    except Exception:
        return 0


def _offer_note(raw, home) -> str:
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return ""
        if os.environ.get("PACKLEADER_NO_NAG") == "1":
            return ""
        if data.get("stop_hook_active") is True:
            return ""
        cwd = data.get("cwd")
        if isinstance(cwd, str) and cwd != "":
            root = cwd
        else:
            root = os.getcwd()
        return offer.message(root, home=home)
    except Exception:
        return ""


def run(stream, home=None, out=None) -> int:
    """Run the Stop hook: the backlog block, then the update offer (BL-88a).

    Never raises. The offer text goes as a last line of the block's
    reason, or alone as {"systemMessage": text} when there is no block.
    """
    if out is None:
        out = sys.stdout
    try:
        raw = stream.read()
        buf = io.StringIO()
        _run_block(io.StringIO(raw), home=home, out=buf)
        text = buf.getvalue()
        note = _offer_note(raw, home)
        if text.strip() != "":
            payload = json.loads(text)
            if note != "":
                payload["reason"] = (
                    payload["reason"]
                    + "\nTell the owner in your reply: " + note
                )
            out.write(json.dumps(payload) + "\n")
        elif note != "":
            out.write(json.dumps({"systemMessage": note}) + "\n")
        return 0
    except Exception:
        return 0
