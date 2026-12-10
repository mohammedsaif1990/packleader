"""`pl guard-sleep`: a Claude Code PreToolUse hook refusing long sleep polling (BL-66)."""

from __future__ import annotations

import json
import os
import re
import sys

LIMIT_S = 60

REASON = (
    "Packleader: refused a %d s sleep. Polling with sleep re-sends the whole "
    "session on every check. Run `pl wait <job>` (or the long command itself) "
    "in the background and wait for the notification. Set "
    "PACKLEADER_NO_GUARD=1 in the Claude Code environment (the \"env\" block "
    "of settings.json) to allow it."
)

_SLEEP_RE = re.compile(
    r"(?:^|[\n;&|(){}`]|\$\(|\b(?:do|then|else)\b)\s*"
    r"(?:start-sleep|sleep)"
    r"(?:\s+-(?P<flag>seconds|s|milliseconds|m))?"
    r"\s+(?P<n>\d+(?:\.\d+)?)(?P<unit>[smhd]?)(?![\w.])",
    re.IGNORECASE,
)

_UNIT_MULT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def longest_sleep(command) -> float | None:
    """Return the longest sleep in seconds found in `command`, or None."""
    try:
        best = None
        for match in _SLEEP_RE.finditer(command):
            try:
                n = float(match.group("n"))
            except (TypeError, ValueError):
                continue
            flag = match.group("flag")
            if flag is not None and flag.lower() in ("milliseconds", "m"):
                seconds = n / 1000
            else:
                unit = (match.group("unit") or "").lower()
                seconds = n * _UNIT_MULT.get(unit, 1)
            if best is None or seconds > best:
                best = seconds
        return best
    except Exception:
        return None


def run(stream, out=None) -> int:
    """Run the PreToolUse hook; print nothing or one deny line, always return 0.

    Never raises: any exception, bad or empty stdin, stdin that is not
    a JSON object, or a missing or non-string field means no output.
    `out` defaults to `sys.stdout`.
    """
    if out is None:
        out = sys.stdout
    try:
        data = json.loads(stream.read())
        if not isinstance(data, dict):
            return 0
        if os.environ.get("PACKLEADER_NO_GUARD") == "1":
            return 0
        if data.get("tool_name") not in ("Bash", "PowerShell"):
            return 0
        tool_input = data.get("tool_input")
        if not isinstance(tool_input, dict):
            return 0
        command = tool_input.get("command")
        if not isinstance(command, str):
            return 0
        seconds = longest_sleep(command)
        if seconds is None or seconds < LIMIT_S:
            return 0
        out.write(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": REASON % int(seconds),
                    }
                }
            )
            + "\n"
        )
        return 0
    except Exception:
        return 0
