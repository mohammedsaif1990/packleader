"""Fixed wording for machine blocks and the check of a Left: line that hands one to the owner (BL-148g)."""

from __future__ import annotations

import re

KINDS = ("memory", "disk", "network")

SENTENCES = {
    "memory": "your memory is low, I'll continue once we have enough memory",
    "disk": "the disk is full, I'll continue once there is enough free space",
    "network": "the remote server is unreachable right now, I'll continue once we have the connection back",
}

PROBES = {
    "memory": "memory:2048",
    "disk": "disk:2048:.",
    "network": "network:HOST:PORT",
}

_KIND_RE = {
    "memory": re.compile(r"\b(?:memory|ram|oom)\b", re.IGNORECASE),
    "disk": re.compile(r"\b(?:disk|free space)\b", re.IGNORECASE),
    "network": re.compile(r"\b(?:network|connection|connectivity|unreachable|offline|vpn|server)\b", re.IGNORECASE),
}

_HANDOFF_RE = re.compile(r"\b(?:tell me when|let me know when|ping me when|say restart|check the connection|once you (?:restart|reconnect|free))\b", re.IGNORECASE)

# What follows a footer label: marks and an optional remark in brackets, then the colon.
LABEL_END = r"\W*(?:\([^()\n]*\)\W*)?:"
_LEFT_RE = re.compile(r"^\W*Left" + LABEL_END, re.IGNORECASE)
# The title of another footer block ends the Left block.
_OTHER_RE = re.compile(r"^\W*(?:Done|Ongoing|Decided)" + LABEL_END, re.IGNORECASE)


def kind_of(line) -> str:
    for kind in KINDS:
        if _KIND_RE[kind].search(line):
            return kind
    return ""


def handoff(message, owner=None) -> tuple:
    if not isinstance(message, str):
        return ("", "")
    inside = False
    for raw in message.splitlines():
        if _LEFT_RE.match(raw):
            inside = True
        elif _OTHER_RE.match(raw):
            inside = False
        if not inside:
            continue
        line = raw.strip()
        if _HANDOFF_RE.search(line):
            kind = kind_of(line)
            if kind == "":
                continue
            if callable(owner) and owner(line):
                continue
            return (kind, line)
    return ("", "")
