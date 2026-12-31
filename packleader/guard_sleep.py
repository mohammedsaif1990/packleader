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


def _strip_text_bodies(command: str) -> str:
    """Return command with the bodies of heredocs and PowerShell here-strings removed."""
    opener_re = re.compile(
        r"(?<!<)<<(?!<)(?P<dash>-?)[ \t]*(?P<q>['\"]?)"
        r"(?P<word>[A-Za-z_][A-Za-z0-9_]*)(?P=q)"
    )
    shells = {"bash", "sh", "zsh", "dash", "ksh"}
    lines = command.split("\n")
    kept = []
    i = 0
    total = len(lines)
    while i < total:
        line = lines[i]
        kept.append(line)
        openers = list(opener_re.finditer(line))
        if openers:
            j = i + 1
            for opener in openers:
                word = opener.group("word")
                dash = opener.group("dash")
                prefix = line[: opener.start()]
                cut = -1
                for k, ch in enumerate(prefix):
                    if ch == ";" or ch == "&" or ch == "|" or ch == "(" or ch == "{" or ch == "`":
                        cut = k
                suffix = prefix[cut + 1 :] if cut >= 0 else prefix
                suffix = suffix.lstrip()
                m = re.match(r"[^\s;&|(){}``]+", suffix)
                first = m.group(0) if m else ""
                last = re.split(r"[/\\]", first)[-1]
                low = last.lower()
                if low.endswith(".exe"):
                    low = low[:-4]
                keep_body = low in shells
                end = None
                k = j
                while k < total:
                    cand = lines[k]
                    if cand.endswith("\r"):
                        cand = cand[:-1]
                    if dash == "-":
                        cand = cand.lstrip("\t")
                    if cand == word:
                        end = k
                        break
                    k += 1
                if end is None:
                    if keep_body:
                        kept.extend(lines[j:])
                    j = total
                else:
                    if keep_body:
                        kept.extend(lines[j:end])
                    kept.append(lines[end])
                    j = end + 1
            i = j
            continue
        stripped = line.rstrip()
        if stripped.endswith("@'") or stripped.endswith('@"'):
            if stripped.endswith("@'"):
                term = "'@"
            else:
                term = '"@'
            j = i + 1
            end = None
            k = j
            while k < total:
                if lines[k].startswith(term):
                    end = k
                    break
                k += 1
            if end is None:
                i = total
            else:
                kept.append(lines[end])
                i = end + 1
            continue
        i += 1
    return "\n".join(kept)


def longest_sleep(command) -> float | None:
    """Return the longest sleep in seconds found in `command`, or None."""
    try:
        best = None
        for match in _SLEEP_RE.finditer(_strip_text_bodies(command)):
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


def polled_seconds(tool_input) -> float | None:
    """The longest sleep of a shell call that the session waits for, from LIMIT_S up, else None.

    A call in the background ends with one notice, so a sleep in it is a watcher and no polling (BL-276).
    """
    command = tool_input.get("command")
    if not isinstance(command, str) or tool_input.get("run_in_background") is True:
        return None
    seconds = longest_sleep(command)
    return None if seconds is None or seconds < LIMIT_S else seconds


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
        seconds = polled_seconds(tool_input)
        if seconds is None:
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
