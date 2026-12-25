"""Packleader working rules block for CLAUDE.md (BL-32)."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from . import fsreplace

RULES_VERSION = 12

BEGIN = "<!-- packleader:rules begin v12 -->"
END = "<!-- packleader:rules end -->"

DEFAULT_PL_NOTES = ".packleader/field-notes.md"
DEFAULT_RH_NOTES = ".radarhound/field-notes.md"


def notes_paths(pl_notes=None, rh_notes=None, environ=None) -> tuple[str, str]:
    if environ is None:
        environ = os.environ
    if pl_notes is not None:
        resolved_pl = pl_notes
    else:
        value = environ.get("PACKLEADER_PL_NOTES", "")
        resolved_pl = value.strip() if value.strip() else DEFAULT_PL_NOTES
    if rh_notes is not None:
        resolved_rh = rh_notes
    else:
        value = environ.get("PACKLEADER_RH_NOTES", "")
        resolved_rh = value.strip() if value.strip() else DEFAULT_RH_NOTES
    return (resolved_pl, resolved_rh)


_BEGIN_RE = re.compile(r"^<!-- packleader:rules begin v(\d+) -->(?=\r?$)", re.MULTILINE)
_END_RE = re.compile(r"^<!-- packleader:rules end -->(?=\r?$)", re.MULTILINE)


class RulesError(Exception):
    """Raised when a rules block is malformed."""


def render(pl_notes=DEFAULT_PL_NOTES, rh_notes=DEFAULT_RH_NOTES) -> str:
    lines = [
        BEGIN,
        "## Packleader working rules",
        "",
        "- End every reply with a footer of titled bullet lists in this order: each title alone on its line, one item",
        "  per bullet, a block with nothing in it left out: **Left (needs you):**, **Left (mine):**, **Ongoing:**,",
        "  **Done:**, **Decided:** (what, and why).",
        "- When nothing is running, take the next open task from the backlog instead of waiting.",
        "- Decide and go on: do not ask the owner what to do next, which option to take or whether to continue. Take the",
        "  option you would recommend, write one line `Decided: <what>, because <why>` and carry on.",
        "  Ask only for what is the owner's: a push, merge, release, tag or deploy that `pl policy show` does not already",
        "  allow; deleting or overwriting what you did not create; spending money; installing or downloading a tool; a",
        "  secret or access you lack; every `stop_for` item.",
        "  Leftovers your tools rebuild are yours to clear: a lock file no running process holds, a cache, build output,",
        "  temporary files.",
        "  When you must ask, first finish all work that does not depend on the answer, then put the question last.",
        "- Finish an implemented round with one background `pl round <batch_dir> -m \"<message>\"` (gate, verify and",
        "  commit in one call); run `pl gate`, `pl verify` or `pl commit` alone only to redo a single step.",
        "- Drive every card with `pl drive next <batch_dir>`: run the command it prints (or do the work its `why:` line",
        "  names), then run it again, until it says `done` or `stopped`. Never skip, reorder or repeat a step yourself and",
        "  never wait for a go between steps; the owner stops a card with `pl drive stop <batch_dir>`.",
        "  Drive cards that do not depend on each other side by side, never one after another: start each long step in",
        "  the background and step the next card while it runs.",
        "- Before you open or merge an MR, run `pl policy show` and follow its `action:` line: with auto-merge on, a clean",
        "  round is merged without asking the owner and you report afterwards; every `stop_for` item still needs the",
        "  owner. With auto-merge off, ask the owner first.",
        "- Keep tokens low: every call re-reads the whole session, so cost grows with calls times context size.",
        "  Never poll with sleep or check loops: start long work in the background and wait for its completion notice.",
        "  Batch small reads into one command, or hand a wide search to a subagent that returns only its conclusion.",
        "- Parallel by default: whatever can run side by side should. When you start a job (Spark, a judge, gates, a build, a review), start the next independent task in the same reply: brief, judge or read the next item, write notes, work in another worktree. Run independent briefs, judges and gates side by side within the host's limits (one heavy build per host). Wait only when every open item depends on the running work or on the owner, and say so in one line.",
        "- Start every long command in the background so its completion reaches you, and set one fallback check at 10 to 20 minutes: read the job's .rc, .done and .out files yourself.",
        "  When you have been silent for 10 minutes, ask why, check that the process is alive and the output grows, and carry on; a completion notice may never come.",
        "- Never end a reply with \"I will go on when X ends\" unless a watcher for X runs: for a build, a review or any process or file that is not a `pl` job, start `pl waitfor --pid <pid>` or `pl waitfor --file <path> --timeout <minutes>` with run_in_background, so its notice wakes you.",
        "  `pl wait <job id>` stays the way to wait for a `pl` job.",
        "- Use the released Packleader (`pl`) and Radarhound (`rh`), installed with `uv tool install packleader@latest`",
        "  and `uv tool install radarhound@latest`; run reviews with the released `rh review`, never a source checkout.",
        "- Never upgrade `pl` or `rh` on your own: uv tools are shared by every session on the machine. An upgrade",
        "  happens only when no `pl job`, `pl wait` or `rh review` runs anywhere; announce it to the other sessions",
        "  before, and the new version after.",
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


def found_version(path):
    """Return the version number of the first rules block in path, or None."""
    p = Path(path)
    try:
        with open(p, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, UnicodeError):
        return None
    match = _BEGIN_RE.search(text)
    if match is None:
        return None
    return int(match.group(1))


def session_hook_present(home=None):
    """Return True when settings.json registers the SessionStart hook that runs pl rules show."""
    try:
        from . import health as _health
        base = Path.home() if home is None else Path(home)
        return _health._hook_present(base / ".claude" / "settings.json", "SessionStart", {HOOK_COMMAND})
    except Exception:
        return False


HOOK_COMMAND = "pl rules show"
NAG_COMMAND = "pl nag || exit 0"
GUARD_COMMAND = "pl guard-sleep || exit 0"
ASK_COMMAND = "pl guard-ask || exit 0"


def _ensure_event_hook(event, entry_hook, home=None) -> str:
    """Register one hook entry under one event in settings.json.

    Returns one word and never raises: "skipped" (no Claude Code, bad
    settings, or any OSError; nothing is written), "present" (a hook
    with the entry's command is already registered under the event),
    or "added" (the entry was appended).
    """
    try:
        base = Path.home() if home is None else Path(home)
        claude_dir = base / ".claude"
        try:
            if not claude_dir.is_dir():
                return "skipped"
        except OSError:
            return "skipped"
        settings = claude_dir / "settings.json"
        try:
            raw = settings.read_bytes()
        except FileNotFoundError:
            data = {}
        except OSError:
            return "skipped"
        else:
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                return "skipped"
            if not isinstance(data, dict):
                return "skipped"
        if "hooks" not in data:
            data["hooks"] = {}
        hooks = data["hooks"]
        if not isinstance(hooks, dict):
            return "skipped"
        if event not in hooks:
            hooks[event] = []
        entries = hooks[event]
        if not isinstance(entries, list):
            return "skipped"
        wanted = set()
        entry_inner = entry_hook.get("hooks")
        if isinstance(entry_inner, list):
            for hook in entry_inner:
                if isinstance(hook, dict) and isinstance(
                    hook.get("command"), str
                ):
                    wanted.add(hook["command"])
        if NAG_COMMAND in wanted:
            wanted.add("pl nag")
        for item in entries:
            if not isinstance(item, dict):
                continue
            inner = item.get("hooks")
            if not isinstance(inner, list):
                continue
            for hook in inner:
                if (
                    isinstance(hook, dict)
                    and hook.get("command") in wanted
                ):
                    return "present"
        entries.append(entry_hook)
        text = json.dumps(data, indent=2) + "\n"
        try:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(claude_dir), prefix="settings-", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
                fsreplace.replace(tmp_name, settings)
            except BaseException:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except OSError:
            return "skipped"
        return "added"
    except Exception:
        return "skipped"


def ensure_hook(home=None) -> str:
    """Register the SessionStart hook so sessions load the rules.

    Returns one word and never raises: "skipped" (no Claude Code, bad
    settings, or any OSError; nothing is written), "present" (the hook
    is already registered), or "added" (the hook was appended).
    """
    return _ensure_event_hook(
        "SessionStart",
        {"hooks": [{"type": "command", "command": HOOK_COMMAND}]},
        home,
    )


def ensure_nag_hook(home=None) -> str:
    """Register the Stop hook so idle sessions see open backlog items.

    Returns one word and never raises: "skipped" (no Claude Code, bad
    settings, or any OSError; nothing is written), "present" (the hook
    is already registered), or "added" (the hook was appended).
    """
    return _ensure_event_hook(
        "Stop",
        {"hooks": [{"type": "command", "command": NAG_COMMAND, "timeout": 120}]},
        home,
    )


def ensure_guard_hook(home=None) -> str:
    """Register the PreToolUse hook so long sleep polling is refused.

    Returns one word and never raises: "skipped" (no Claude Code, bad
    settings, or any OSError; nothing is written), "present" (the hook
    is already registered), or "added" (the hook was appended).
    """
    return _ensure_event_hook(
        "PreToolUse",
        {
            "matcher": "Bash|PowerShell",
            "hooks": [
                {"type": "command", "command": GUARD_COMMAND, "timeout": 30}
            ],
        },
        home,
    )


def ensure_ask_hook(home=None) -> str:
    """Register the PreToolUse hook for the ask-the-user dialog.

    Returns one word and never raises: "skipped" (no Claude Code, bad
    settings, or any OSError; nothing is written), "present" (the hook
    is already registered), or "added" (the hook was appended).
    """
    return _ensure_event_hook(
        "PreToolUse",
        {
            "matcher": "AskUserQuestion",
            "hooks": [
                {"type": "command", "command": ASK_COMMAND, "timeout": 30}
            ],
        },
        home,
    )
