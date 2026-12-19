"""Say the next pipeline step of a round from its state file (BL-148a)."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from .pipeline import rounds, state
from . import config, policy

STOP_FILE = "drive.stop"
LOG_FILE = "drive.log"
JUDGE_MIN_TRIES = 3
STALL_ROUNDS = 3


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


def judge_decision(scores, min_score):
    newest = scores[-1]
    if newest >= min_score:
        return {
            "decision": "pass",
            "why": "score %s is at least %s" % (newest, min_score),
        }
    if len(scores) < 4:
        return {
            "decision": "again",
            "why": "no pass yet (%d tried); judge again" % len(scores),
        }
    best = max(scores[:-1])
    if newest > best:
        return {
            "decision": "accept",
            "why": "score %s beats the best earlier score %s (%d tried); use this brief"
            % (newest, best, len(scores)),
        }
    return {
        "decision": "again",
        "why": "score %s does not beat the best earlier score %s; judge again"
        % (newest, best),
    }


def review_decision(results):
    newest = results[-1]
    real = newest.get("real", 0)
    edge = newest.get("edge", 0)
    if real == 0:
        return {
            "decision": "done",
            "why": "no real finding left; log %s edge finding(s) to the backlog"
            % edge,
        }
    if len(results) >= STALL_ROUNDS:
        last3 = [item.get("real", 0) for item in results[-3:]]
        if last3[0] <= last3[1] <= last3[2]:
            return {
                "decision": "stall",
                "why": "real findings did not fall in the last 3 rounds"
                " (%s, %s, %s); report to the owner"
                % (last3[0], last3[1], last3[2]),
            }
    return {
        "decision": "fix",
        "why": "%s real finding(s) to fix in round %d" % (real, len(results)),
    }


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def append_log(batch_dir, record):
    line = json.dumps(record, sort_keys=True) + "\n"
    path = os.path.join(batch_dir, LOG_FILE)
    with open(path, mode="a", encoding="ascii", newline="\n") as handle:
        handle.write(line)


def read_log(batch_dir):
    path = os.path.join(batch_dir, LOG_FILE)
    try:
        with open(path, encoding="ascii") as handle:
            text = handle.read()
    except FileNotFoundError:
        return []
    records = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        records.append(item)
    return records


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _no_folder(batch_dir):
    print(
        "packleader: error: no such folder: %s" % batch_dir,
        file=sys.stderr,
    )
    return 2


def run_judge(batch_dir, score, min_score, root):
    if not os.path.isdir(batch_dir):
        return _no_folder(batch_dir)
    if (
        not isinstance(score, int)
        or isinstance(score, bool)
        or score < 1
        or score > 10
    ):
        print(
            "packleader: error: --score must be 1 to 10",
            file=sys.stderr,
        )
        return 2
    if min_score is not None and (
        not isinstance(min_score, int)
        or isinstance(min_score, bool)
        or min_score < 1
        or min_score > 10
    ):
        print(
            "packleader: error: --min must be 1 to 10",
            file=sys.stderr,
        )
        return 2
    if min_score is None:
        loaded = config.load(root)
        if not loaded.errors:
            min_score = policy.effective(
                loaded.data, policy.user_auto_merge()
            )["min_judge_score"]
        else:
            min_score = 8
    series = []
    for record in read_log(batch_dir):
        if record.get("kind") != "judge":
            continue
        if record.get("decision") in ("pass", "accept"):
            series = []
            continue
        value = record.get("score")
        if _is_int(value):
            series.append(value)
    series.append(score)
    found = judge_decision(series, min_score)
    stall = (
        found["decision"] == "again"
        and len(series) >= 6
        and max(series[-3:]) <= max(series[:-3])
    )
    record = {
        "at": _utc_now(),
        "kind": "judge",
        "score": score,
        "decision": found["decision"],
    }
    if stall:
        record["stall"] = True
    append_log(batch_dir, record)
    print("judge: %s" % found["decision"])
    print("why: %s" % found["why"])
    if stall:
        print(
            "stall: 3 tries in a row with no new best score (best %s); judging goes on"
            % max(series[:-3])
        )
    return 0


def run_review(batch_dir, real, edge):
    if not os.path.isdir(batch_dir):
        return _no_folder(batch_dir)
    if real < 0 or edge < 0:
        print(
            "packleader: error: --real and --edge must be 0 or more",
            file=sys.stderr,
        )
        return 2
    earlier = []
    for record in read_log(batch_dir):
        if record.get("kind") != "review":
            continue
        if record.get("decision") in ("done", "stall"):
            earlier = []
            continue
        got_real = record.get("real")
        got_edge = record.get("edge")
        if _is_int(got_real) and _is_int(got_edge):
            earlier.append({"real": got_real, "edge": got_edge})
    earlier.append({"real": real, "edge": edge})
    found = review_decision(earlier)
    append_log(
        batch_dir,
        {
            "at": _utc_now(),
            "kind": "review",
            "real": real,
            "edge": edge,
            "decision": found["decision"],
        },
    )
    print("review: %s" % found["decision"])
    print("why: %s" % found["why"])
    return 0


def run_log(batch_dir):
    if not os.path.isdir(batch_dir):
        return _no_folder(batch_dir)
    records = read_log(batch_dir)
    if not records:
        print("drive log: empty")
        return 0
    for record in records:
        head = "%s %s" % (record.get("at", "?"), record.get("kind", "?"))
        rest = [
            "%s=%s" % (key, record[key])
            for key in sorted(record)
            if key not in ("at", "kind")
        ]
        if rest:
            print(head + " " + " ".join(rest))
        else:
            print(head)
    return 0
