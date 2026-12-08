"""`pl nag`: a Claude Code Stop hook pointing idle sessions at the backlog (BL-38)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import status


NAG_LIMIT = 2


def _reason(backlog_path, items) -> str:
    lines = [
        "Packleader: no job is running and the backlog has open items (%s)."
        % backlog_path
    ]
    for item in items:
        lines.append("- %s" % item)
    lines.append(
        "Take the next item you can do without the owner. If every open item"
        " waits on the owner, say so in one line and stop."
    )
    return "\n".join(lines)


def run(stream, home=None, out=None) -> int:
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
        if data.get("stop_hook_active") is True:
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
        if not os.path.exists(backlog_path):
            return 0
        left = status.read_left(backlog_path)
        if not left or left[0].startswith("left: cannot read"):
            return 0
        try:
            has_jobs = (Path(root) / ".packleader" / "jobs").is_dir()
        except OSError:
            has_jobs = False
        if has_jobs:
            collected = status.collect(root, peek=True)
            if collected.get("ongoing"):
                return 0
        session_id = data.get("session_id")
        if (
            not isinstance(session_id, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,100}", session_id) is None
        ):
            return 0
        key = hashlib.sha256("\n".join(left).encode("utf-8")).hexdigest()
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
            return 0
        count = stored + 1 if stored is not None else 1
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps({"key": key, "count": count}), encoding="utf-8"
            )
        except OSError:
            pass
        out.write(
            json.dumps({"decision": "block", "reason": _reason(backlog_path, left)})
            + "\n"
        )
        return 0
    except Exception:
        return 0
