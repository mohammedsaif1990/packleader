"""Packleader working rules block for CLAUDE.md (BL-32)."""

from __future__ import annotations

import re
from pathlib import Path

RULES_VERSION = 1

BEGIN = "<!-- packleader:rules begin v1 -->"
END = "<!-- packleader:rules end -->"

DEFAULT_PL_NOTES = ".packleader/field-notes.md"
DEFAULT_RH_NOTES = ".radarhound/field-notes.md"

_BEGIN_RE = re.compile(r"^<!-- packleader:rules begin v\d+ -->(?=\r?$)", re.MULTILINE)
_END_RE = re.compile(r"^<!-- packleader:rules end -->(?=\r?$)", re.MULTILINE)


class RulesError(Exception):
    """Raised when a rules block is malformed."""


def render(pl_notes=DEFAULT_PL_NOTES, rh_notes=DEFAULT_RH_NOTES) -> str:
    lines = [
        BEGIN,
        "## Packleader working rules",
        "",
        "- End every reply with three labelled lines: **Done:** what finished, **Ongoing:** what is running now,",
        "  **Left:** what remains, starting with what needs the owner.",
        "- When nothing is running, take the next open task from the backlog instead of waiting.",
        "- Use the released Packleader (`pl`) and Radarhound (`rh`), installed with `uv tool install packleader@latest`",
        "  and `uv tool install radarhound@latest`; run reviews with the released `rh review`, never a source checkout.",
        "- This project tests both tools. When one crashes, misleads, or lacks something you need, add one line to its",
        "  field notes: Packleader to `%s`, Radarhound to `%s`. Format: `- <date>, <project>," % (pl_notes, rh_notes),
        "  <tool> <version>: what you did, what happened, what you expected`. Shape only: no secrets or customer data.",
        "  Do not edit either tool's code from this project.",
        END,
    ]
    return "\n".join(lines)


def target(root=".", user=False) -> Path:
    if user:
        return Path.home() / ".claude" / "CLAUDE.md"
    return Path(root) / "CLAUDE.md"


def install(path, block) -> str:
    p = Path(path)
    try:
        with open(p, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except FileNotFoundError:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as handle:
            handle.write(block + "\n")
        return "created"
    use_crlf = "\r\n" in text
    nl = "\r\n" if use_crlf else "\n"
    rendered = block.replace("\n", "\r\n") if use_crlf else block
    if text.strip() == "" or text.lstrip("\ufeff").strip() == "":
        bom = "\ufeff" if text.startswith("\ufeff") else ""
        new_text = bom + rendered + nl
        if new_text == text:
            return "unchanged"
        with open(p, "w", encoding="utf-8", newline="") as handle:
            handle.write(new_text)
        return "updated"
    begin_match = _BEGIN_RE.search(text)
    if begin_match is None:
        fixed = text
        if not fixed.endswith("\n"):
            fixed += nl
        new_text = fixed + nl + rendered + nl
        if new_text == text:
            return "unchanged"
        with open(p, "w", encoding="utf-8", newline="") as handle:
            handle.write(new_text)
        return "updated"
    end_match = _END_RE.search(text, begin_match.end())
    if end_match is None:
        raise RulesError("%s: packleader rules block has no end marker" % p)
    new_text = text[: begin_match.start()] + rendered + text[end_match.end() :]
    if new_text == text:
        return "unchanged"
    with open(p, "w", encoding="utf-8", newline="") as handle:
        handle.write(new_text)
    return "updated"


def check(path, block) -> str:
    p = Path(path)
    try:
        with open(p, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except FileNotFoundError:
        return "missing"
    except OSError:
        raise
    begin_match = _BEGIN_RE.search(text)
    if begin_match is None:
        return "missing"
    end_match = _END_RE.search(text, begin_match.end())
    if end_match is None:
        return "outdated"
    found = text[begin_match.start() : end_match.end()].replace("\r\n", "\n")
    if found == block.replace("\r\n", "\n"):
        return "ok"
    return "outdated"
