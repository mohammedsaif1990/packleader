"""Machine state for one batch: `state.json` and the tracker block (B5a-2)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from .. import fsreplace

BEGIN = "<!-- pl:state begin -->"
END = "<!-- pl:state end -->"

_STEP_RE = re.compile(r"^[a-z][a-z-]*$")

STEP_ORDER = ("brief", "gate", "judge", "put", "implement", "verify", "gates", "commit", "review", "triage")

_STEP_INDEX = {name: i for i, name in enumerate(STEP_ORDER)}


def latest_step(steps):
    """Return the (name, entry) with the greatest `at`, pipeline order on ties."""
    if not isinstance(steps, dict) or not steps:
        return None
    best_key = None
    best = None
    for name, detail in steps.items():
        if isinstance(detail, dict):
            cur = detail.get("at", "")
        else:
            cur = ""
        if not isinstance(cur, str):
            cur = str(cur)
        if name in _STEP_INDEX:
            group = 0
            rank = _STEP_INDEX[name]
        else:
            group = 1
            rank = name
        key = (cur, group, rank)
        if best_key is None or key > best_key:
            best_key = key
            best = (name, detail)
    return best


class StateError(Exception):
    """Bad `state.json` content, step name, or round reference."""


def _utc_now():
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _base_name(path):
    return re.split(r"[\\/]", path)[-1]


def load(batch_dir):
    """Read `<batch_dir>/state.json`; default when missing."""
    base = Path(batch_dir)
    path = base / "state.json"
    if not path.exists():
        return {"schema": 1, "batch": base.name, "members": {}}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise StateError("bad state file %s: %s" % (path, exc))
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise StateError("bad state file %s: not valid JSON (%s)" % (path, exc))
    if not isinstance(data, dict):
        raise StateError("bad state file %s: top level must be an object" % path)
    schema = data.get("schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema != 1:
        raise StateError("bad state file %s: schema must be the int 1" % path)
    members = data.get("members")
    if not isinstance(members, dict):
        raise StateError("bad state file %s: members must be an object" % path)
    for member, value in members.items():
        if not isinstance(value, dict) or not isinstance(value.get("rounds"), list):
            raise StateError(
                "bad state file %s: member %s must hold a rounds list"
                % (path, member)
            )
        for rnd in value["rounds"]:
            if (
                not isinstance(rnd, dict)
                or not isinstance(rnd.get("n"), int)
                or isinstance(rnd.get("n"), bool)
                or not isinstance(rnd.get("steps"), dict)
            ):
                raise StateError(
                    "bad state file %s: member %s has a bad round "
                    "(a dict with an int n and a dict steps is required)"
                    % (path, member)
                )
    return data


def save(batch_dir, data):
    """Write `state.json` atomically with sorted keys."""
    base = Path(batch_dir)
    tmp = base / "state.json.tmp"
    dst = base / "state.json"
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    tmp.write_text(text, encoding="utf-8", newline="\n")
    fsreplace.replace(tmp, dst)


def add_round(data, member, *, brief, brief_sha1, worktree, branch, base_sha, host=None):
    """Append a round for `member`; return its `n`."""
    members = data.setdefault("members", {})
    entry = members.setdefault(member, {"rounds": []})
    rounds = entry.setdefault("rounds", [])
    highest = 0
    for rnd in rounds:
        num = rnd.get("n") if isinstance(rnd, dict) else None
        if isinstance(num, int) and not isinstance(num, bool) and num > highest:
            highest = num
    num = highest + 1
    item = {
        "n": num,
        "brief": brief,
        "brief_sha1": brief_sha1,
        "worktree": worktree,
        "branch": branch,
        "base_sha": base_sha,
        "steps": {},
    }
    if host is not None:
        item["host"] = host
    rounds.append(item)
    return num


def set_step(data, member, n, step, **fields):
    """Record `steps[step]` on the round whose `n` equals `n`."""
    if not _STEP_RE.match(step):
        raise StateError("bad step name %s" % step)
    target = None
    members = data.get("members")
    if isinstance(members, dict):
        entry = members.get(member)
        if isinstance(entry, dict):
            rounds = entry.get("rounds")
            if isinstance(rounds, list):
                for rnd in rounds:
                    if isinstance(rnd, dict) and rnd.get("n") == n:
                        target = rnd
                        break
    if target is None:
        raise StateError("no round %s for member %s" % (n, member))
    steps = target.setdefault("steps", {})
    steps[step] = {"at": _utc_now(), **fields}


def last_round(data, member):
    """Return the round with the highest `n`, or `None`."""
    members = data.get("members")
    if not isinstance(members, dict):
        return None
    entry = members.get(member)
    if not isinstance(entry, dict):
        return None
    rounds = entry.get("rounds")
    if not isinstance(rounds, list) or not rounds:
        return None
    best = None
    best_n = None
    for rnd in rounds:
        if not isinstance(rnd, dict):
            continue
        num = rnd.get("n")
        if not isinstance(num, int) or isinstance(num, bool):
            continue
        if best is None or num > best_n:
            best = rnd
            best_n = num
    return best


def _shown_rounds(rounds):
    """The last round of each worktree that has no commit yet, and always the last round of all, by number."""
    last = {}
    for rnd in rounds:
        num = rnd.get("n") if isinstance(rnd, dict) else None
        if not isinstance(num, int) or isinstance(num, bool):
            continue
        place = (rnd.get("host"), rnd.get("worktree"))
        if place not in last or num > last[place]["n"]:
            last[place] = rnd
    shown = sorted(last.values(), key=lambda rnd: rnd["n"])
    return [rnd for rnd in shown if rnd is shown[-1] or "commit" not in (rnd.get("steps") or {})]


def render(data):
    """Return the tracker block: the last round of each member, and its rounds in other worktrees that are not committed."""
    lines = [
        BEGIN,
        "| member | round | brief | last step | at |",
        "|---|---|---|---|---|",
    ]
    members = data.get("members", {})
    for member in sorted(members):
        entry = members[member]
        if not isinstance(entry, dict):
            continue
        rounds = entry.get("rounds")
        if not isinstance(rounds, list) or not rounds:
            continue
        for rnd in _shown_rounds(rounds):
            brief = rnd.get("brief", "")
            base = _base_name(brief) if isinstance(brief, str) else ""
            chosen = latest_step(rnd.get("steps"))
            if chosen is None:
                last_step = "-"
                at = "-"
            else:
                last_step = chosen[0]
                detail = chosen[1]
                if isinstance(detail, dict):
                    cur = detail.get("at", "")
                else:
                    cur = ""
                if not isinstance(cur, str):
                    cur = str(cur)
                at = cur if cur != "" else "-"
            lines.append(
                "| %s | %s | %s | %s | %s |" % (member, rnd["n"], base, last_step, at)
            )
    lines.append(END)
    return "\n".join(lines) + "\n"


def write_tracker(batch_dir, data):
    """Insert or append `render(data)` in `<batch_dir>/tracker.md`."""
    path = Path(batch_dir) / "tracker.md"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    block = render(data)
    begin = text.find(BEGIN)
    if begin != -1:
        end = text.find(END, begin)
        if end != -1:
            cut = text.find("\n", end)
            after = cut + 1 if cut != -1 else len(text)
            path.write_text(text[:begin] + block + text[after:], encoding="utf-8", newline="\n")
            return
    if text == "" or text.endswith("\n"):
        path.write_text(text + block, encoding="utf-8", newline="\n")
    else:
        path.write_text(text + "\n" + block, encoding="utf-8", newline="\n")
