"""List every open batch and round (`pl left`)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .pipeline import state
from .plan import NUMBERED_RE

_CLOSED_RE = re.compile(r"^Closed:")


def _is_closed(plan_path):
    try:
        text = plan_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    for line in text.splitlines():
        if _CLOSED_RE.match(line):
            return True
    return False


def _batch_key(path):
    match = NUMBERED_RE.match(path.name)
    return (int(match.group(1)), path.name)


def collect(root):
    """Return one open entry per uncommitted member round, in batch order."""
    audit = Path(root) / "audit"
    if not audit.is_dir():
        raise FileNotFoundError("no audit folder at %s" % audit)
    batches = sorted(
        (
            child
            for child in audit.iterdir()
            if child.is_dir()
            and NUMBERED_RE.match(child.name)
            and ((child / "plan.md").is_file() or (child / "state.json").is_file())
        ),
        key=_batch_key,
    )
    entries = []
    for batch_dir in batches:
        name = batch_dir.name
        if _is_closed(batch_dir / "plan.md"):
            continue
        try:
            data = state.load(batch_dir)
        except (state.StateError, OSError) as exc:
            entries.append(
                {
                    "batch": name,
                    "member": None,
                    "round": None,
                    "step": None,
                    "outcome": None,
                    "reason": "bad state file: " + str(exc),
                }
            )
            continue
        members = data.get("members", {})
        if not isinstance(members, dict):
            members = {}
        any_round = False
        for member in sorted(members):
            rnd = state.last_round(data, member)
            if rnd is None:
                continue
            any_round = True
            steps = rnd.get("steps", {})
            if not isinstance(steps, dict):
                steps = {}
            if "commit" in steps:
                continue
            latest = state.latest_step(steps)
            if latest is None:
                entries.append(
                    {
                        "batch": name,
                        "member": member,
                        "round": rnd["n"],
                        "step": None,
                        "outcome": None,
                        "reason": "round %d not committed, last step none" % rnd["n"],
                    }
                )
            else:
                step_name, detail = latest
                if isinstance(detail, dict):
                    outcome = detail.get("outcome")
                else:
                    outcome = None
                entries.append(
                    {
                        "batch": name,
                        "member": member,
                        "round": rnd["n"],
                        "step": step_name,
                        "outcome": outcome,
                        "reason": "round %d not committed, last step %s" % (rnd["n"], step_name),
                    }
                )
        if not any_round:
            entries.append(
                {
                    "batch": name,
                    "member": None,
                    "round": None,
                    "step": None,
                    "outcome": None,
                    "reason": "planned, no round yet",
                }
            )
    return entries


def run(root, as_json=False, out=None):
    """Print the open batches under root; return 0, 1, or 2."""
    if out is None:
        out = print
    audit = Path(root) / "audit"
    if not audit.is_dir():
        print("pl left: no audit folder at %s" % audit, file=sys.stderr)
        return 2
    entries = collect(root)
    if as_json:
        out(json.dumps({"open": entries, "count": len(entries)}))
    else:
        for entry in entries:
            if entry["member"] is None:
                line = "%s: %s" % (entry["batch"], entry["reason"])
            else:
                line = "%s %s: %s" % (entry["batch"], entry["member"], entry["reason"])
            if entry["outcome"] is not None:
                line += " (outcome %s)" % entry["outcome"]
            out(line)
        if not entries:
            out("left: none")
        else:
            batches = len({entry["batch"] for entry in entries})
            out("left: %d open in %d batches" % (len(entries), batches))
    return 1 if entries else 0
