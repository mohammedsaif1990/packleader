"""Say the next pipeline step of a round from its state file (BL-148a)."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from .pipeline import rounds, state

STOP_FILE = "drive.stop"


def next_step(batch, member, n, rnd, stopped, root):
    suffix = "" if root == "." else " --root " + root
    where = "%s --member %s --round %d" % (batch, member, n)
    if stopped:
        return {
            "action": "stopped",
            "command": None,
            "why": "stopped by the owner; run pl drive resume <batch> to go on",
        }
    steps = rnd.get("steps", {})
    if not isinstance(steps, dict):
        steps = {}
    commit = steps.get("commit")
    if (
        isinstance(commit, dict)
        and isinstance(commit.get("sha"), str)
        and commit.get("sha") != ""
    ):
        if "review" not in steps:
            return {
                "action": "review",
                "command": None,
                "why": "round committed; run the review of the commit",
            }
        if "triage" not in steps:
            return {
                "action": "triage",
                "command": None,
                "why": "review recorded; triage its findings",
            }
        return {
            "action": "done",
            "command": None,
            "why": "committed, reviewed and triaged",
        }
    text = rounds.implement_refusal(steps, n, member)
    if text is not None:
        current = steps.get("implement")
        if isinstance(current, dict) and current.get("outcome") == "RUNNING":
            job = current.get("job")
            if isinstance(job, str) and job != "":
                command = "pl wait " + job
            else:
                command = None
            return {"action": "wait", "command": command, "why": text}
        return {
            "action": "implement",
            "command": "pl implement " + where + suffix,
            "why": text,
        }
    verify = steps.get("verify")
    if isinstance(verify, dict) and verify.get("outcome") == "fail":
        detail = "no detail"
        findings = verify.get("findings")
        if isinstance(findings, list):
            for item in findings:
                if (
                    isinstance(item, dict)
                    and item.get("kind") == "fail"
                    and isinstance(item.get("text"), str)
                ):
                    detail = item.get("text")
                    break
        return {
            "action": "fix",
            "command": None,
            "why": "verify failed: " + detail,
        }
    return {
        "action": "round",
        "command": 'pl round ' + where + ' -m "MESSAGE"' + suffix,
        "why": "implemented; gate, verify and commit the round",
    }


def run_next(batch_dir, member, round_n, root, as_json):
    try:
        data = state.load(batch_dir)
    except (state.StateError, OSError) as exc:
        print("packleader: error: %s" % exc, file=sys.stderr)
        return 2
    members = data.get("members", {})
    if not isinstance(members, dict):
        members = {}
    suffix = "" if root == "." else " --root " + root
    if not members:
        result = {
            "action": "put",
            "command": "pl put %s BRIEF --worktree SLUG%s" % (batch_dir, suffix),
            "why": "no round yet; judge the brief, then place it",
            "member": None,
            "round": None,
        }
    else:
        try:
            member, n, rnd = rounds.resolve(data, batch_dir, member, round_n)
        except rounds.RoundError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
        stopped = os.path.exists(os.path.join(batch_dir, STOP_FILE))
        base = next_step(batch_dir, member, n, rnd, stopped, root)
        result = dict(base)
        result["member"] = member
        result["round"] = n
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        command = result["command"] if result["command"] is not None else "-"
        print("next: %s" % result["action"])
        print("command: %s" % command)
        print("why: %s" % result["why"])
    return 0


def run_stop(batch_dir):
    if not os.path.isdir(batch_dir):
        print(
            "packleader: error: no such folder: %s" % batch_dir,
            file=sys.stderr,
        )
        return 2
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n"
    marker = Path(os.path.join(batch_dir, STOP_FILE))
    marker.write_text(stamp, encoding="ascii", newline="\n")
    print("drive: stopped %s" % batch_dir)
    return 0


def run_resume(batch_dir):
    if not os.path.isdir(batch_dir):
        print(
            "packleader: error: no such folder: %s" % batch_dir,
            file=sys.stderr,
        )
        return 2
    marker = os.path.join(batch_dir, STOP_FILE)
    if not os.path.exists(marker):
        print("drive: %s was not stopped" % batch_dir)
        return 0
    os.remove(marker)
    print("drive: resumed %s" % batch_dir)
    return 0
