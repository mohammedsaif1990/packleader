"""Say the next pipeline step of a round from its state file (BL-148a)."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from .pipeline import rounds, state
from . import blocks, config, policy, probe as probe_mod

BACKGROUND_ACTIONS = ("implement", "wait", "round", "blocked")

STOP_FILE = "drive.stop"
BLOCK_FILE = "drive.blocked"
BLOCK_TIMEOUT_MIN = 60
LOG_FILE = "drive.log"
JUDGE_MIN_TRIES = 3
STALL_ROUNDS = 3
# Allow-listed fixes per block kind. Empty: no fix is safe without the owner.
FIXES = {}


def mode_of(result):
    action = result.get("action")
    if action in BACKGROUND_ACTIONS and result.get("command") is not None:
        return "background"
    if action in ("done", "stopped"):
        return "none"
    if action == "error":
        return "error"
    return "session"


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
                "why": "round committed; run the review of the commit, then record it with "
                "pl drive review %s --from FILE (the review JSON; without one, --real COUNT)" % where,
            }
        review = steps.get("review")
        if isinstance(review, dict) and review.get("decision") in ("fix", "stall"):
            why = (
                "review found %s real finding(s); write a fix brief and pl put it as a new round"
                % review.get("real")
            )
            if review.get("decision") == "stall":
                why += "; stall noted (the real count did not fall in 3 rounds)"
            return {"action": "fix", "command": None, "why": why}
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
    text = rounds.implement_refusal(steps, n, member, root)
    if text is not None:
        current = steps.get("implement")
        if (
            isinstance(current, dict)
            and current.get("outcome") == "RUNNING"
            and rounds.ended_try(root, current) is None
        ):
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


def _put_result(batch_dir, suffix):
    return {
        "action": "put",
        "command": "pl put %s BRIEF --worktree SLUG%s" % (batch_dir, suffix),
        "why": "no round yet; judge the brief, then place it",
        "member": None,
        "round": None,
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
    stopped = os.path.exists(os.path.join(batch_dir, STOP_FILE))
    block = None if stopped else _block_check(batch_dir)
    if block is not None and "action" in block:
        result = dict(block)
        result["member"] = None
        result["round"] = None
        if as_json:
            print(json.dumps(result, indent=2))
        else:
            command = result["command"] if result["command"] is not None else "-"
            print("next: %s" % result["action"])
            print("command: %s" % command)
            print("why: %s" % result["why"])
        if result.get("action") == "error":
            return 2
        return 0
    if not members:
        result = _put_result(batch_dir, suffix)
    else:
        try:
            member, n, rnd = rounds.resolve(data, batch_dir, member, round_n)
        except rounds.RoundError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
        base = next_step(batch_dir, member, n, rnd, stopped, root)
        result = dict(base)
        result["member"] = member
        result["round"] = n
    if block is not None and "resumed" in block:
        result["resumed"] = block["resumed"]
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        if "resumed" in result:
            print("resumed: %s" % result["resumed"])
        command = result["command"] if result["command"] is not None else "-"
        print("next: %s" % result["action"])
        print("command: %s" % command)
        print("why: %s" % result["why"])
    return 0


def run_next_many(batch_dirs, member, round_n, root, as_json):
    if len(batch_dirs) == 1:
        single = batch_dirs[0]
        try:
            data = state.load(single)
        except (state.StateError, OSError):
            return run_next(single, member, round_n, root, as_json)
        members = data.get("members", {})
        if not isinstance(members, dict):
            members = {}
        if member is not None or len(members) <= 1:
            return run_next(single, member, round_n, root, as_json)
    if len(batch_dirs) > 1 and (member is not None or round_n is not None):
        print(
            "packleader: error: --member and --round need one batch folder",
            file=sys.stderr,
        )
        return 2
    suffix = "" if root == "." else " --root " + root
    results = []
    for batch_dir in batch_dirs:
        try:
            data = state.load(batch_dir)
        except (state.StateError, OSError) as exc:
            results.append(
                {
                    "action": "error",
                    "batch": batch_dir,
                    "command": None,
                    "member": None,
                    "mode": "error",
                    "round": None,
                    "why": str(exc),
                }
            )
            continue
        members = data.get("members", {})
        if not isinstance(members, dict):
            members = {}
        stopped = os.path.exists(os.path.join(batch_dir, STOP_FILE))
        block = None if stopped else _block_check(batch_dir)
        if block is not None and "action" in block:
            result = dict(block)
            result["batch"] = batch_dir
            result["member"] = None
            result["round"] = None
            result["mode"] = mode_of(result)
            results.append(result)
            continue
        resumed = block.get("resumed") if block is not None else None
        if not members:
            result = _put_result(batch_dir, suffix)
            result["batch"] = batch_dir
            result["mode"] = mode_of(result)
            if resumed is not None:
                result["resumed"] = resumed
            results.append(result)
            continue
        for name in sorted(members):
            rnd = state.last_round(data, name)
            if rnd is None:
                results.append(
                    {
                        "action": "error",
                        "batch": batch_dir,
                        "command": None,
                        "member": name,
                        "mode": "error",
                        "round": None,
                        "why": "no rounds for member %s in %s" % (name, batch_dir),
                    }
                )
                continue
            base = next_step(batch_dir, name, rnd.get("n"), rnd, stopped, root)
            result = dict(base)
            result["batch"] = batch_dir
            result["member"] = name
            result["round"] = rnd.get("n")
            result["mode"] = mode_of(result)
            if resumed is not None:
                result["resumed"] = resumed
            results.append(result)
    background = sum(1 for item in results if item.get("mode") == "background")
    session = sum(1 for item in results if item.get("mode") == "session")
    if as_json:
        steps = []
        for item in results:
            step = {
                "action": item["action"],
                "batch": item["batch"],
                "command": item["command"],
                "member": item["member"],
                "mode": item["mode"],
                "round": item["round"],
                "why": item["why"],
            }
            if "resumed" in item:
                step["resumed"] = item["resumed"]
            steps.append(step)
        print(json.dumps({"steps": steps, "background": background, "session": session}, indent=2))
    else:
        for item in results:
            print("batch: %s" % item["batch"])
            print("member: %s" % (item["member"] if item["member"] is not None else "-"))
            if "resumed" in item:
                print("resumed: %s" % item["resumed"])
            print("next: %s" % item["action"])
            print("command: %s" % (item["command"] if item["command"] is not None else "-"))
            print("why: %s" % item["why"])
            print("mode: %s" % item["mode"])
            print("")
        print("start now: %d in the background, %d in this session" % (background, session))
    if any(item.get("action") == "error" for item in results):
        return 2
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


def block_spec(kind, mb, host, port, path):
    if kind == "memory":
        spec = "memory:%d" % (2048 if mb is None else mb)
    elif kind == "disk":
        spec = "disk:%d:%s" % (2048 if mb is None else mb, path)
    elif kind == "network":
        if host is None or port is None:
            raise probe_mod.ProbeError("--kind network needs --host and --port")
        spec = "network:%s:%d" % (host, port)
    else:
        raise probe_mod.ProbeError("unknown block kind %r" % kind)
    probe_mod.parse(spec)
    return spec


def _spec_arg(spec):
    for ch in spec:
        if ch.isspace():
            return '"%s"' % spec
    return spec


def run_blocked(batch_dir, kind, mb=None, host=None, port=None, path=None, timeout_min=BLOCK_TIMEOUT_MIN):
    if not os.path.isdir(batch_dir):
        return _no_folder(batch_dir)
    if not _is_int(timeout_min) or timeout_min <= 0:
        print("packleader: error: --timeout must be > 0", file=sys.stderr)
        return 2
    if path is None:
        path = batch_dir
    if kind == "disk":
        path = os.path.abspath(path)
    try:
        spec = block_spec(kind, mb, host, port, path)
    except probe_mod.ProbeError as exc:
        print("packleader: error: %s" % exc, file=sys.stderr)
        return 2
    marker = os.path.join(batch_dir, BLOCK_FILE)
    with open(marker, mode="w", encoding="ascii", newline="\n") as handle:
        handle.write(json.dumps({"kind": kind, "probe": spec, "since": _utc_now(), "timeout": timeout_min}, sort_keys=True) + "\n")
    append_log(batch_dir, {"at": _utc_now(), "kind": "blocked", "block": kind, "probe": spec})
    print("drive: blocked %s (%s)" % (batch_dir, kind))
    print("say: " + blocks.SENTENCES[kind])
    fixes = FIXES.get(kind)
    if fixes:
        print("fix: " + ", ".join(fixes))
    else:
        print("fix: none on the allow-list")
    print("watch: pl waitfor --probe %s --timeout %d" % (_spec_arg(spec), timeout_min))
    return 0


def _block_check(batch_dir):
    path = os.path.join(batch_dir, BLOCK_FILE)
    try:
        with open(path, encoding="ascii") as handle:
            text = handle.read()
    except FileNotFoundError:
        return None
    except OSError:
        return None
    try:
        marker = json.loads(text)
    except ValueError:
        marker = None
    if not isinstance(marker, dict):
        return {"action": "error", "command": None, "why": "bad block marker %s: delete it or run pl drive blocked again" % path}
    kind = marker.get("kind")
    spec = marker.get("probe")
    if kind not in blocks.KINDS or not isinstance(spec, str):
        return {"action": "error", "command": None, "why": "bad block marker %s: delete it or run pl drive blocked again" % path}
    try:
        parsed = probe_mod.parse(spec)
    except probe_mod.ProbeError:
        return {"action": "error", "command": None, "why": "bad block marker %s: delete it or run pl drive blocked again" % path}
    timeout = marker.get("timeout")
    if not _is_int(timeout) or timeout <= 0:
        timeout = BLOCK_TIMEOUT_MIN
    try:
        ok, detail = probe_mod.check(parsed)
    except probe_mod.ProbeError as exc:
        return {"action": "error", "command": None, "why": "block probe %s: %s" % (spec, exc)}
    if not ok:
        return {"action": "blocked", "command": "pl waitfor --probe %s --timeout %d" % (_spec_arg(spec), timeout), "why": blocks.SENTENCES[kind] + "; last check: " + detail}
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    append_log(batch_dir, {"at": _utc_now(), "kind": "unblocked", "block": kind, "detail": detail})
    return {"resumed": "%s (%s)" % (kind, detail)}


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


def run_judge(batch_dir, score, min_score, root, from_file=None):
    if not os.path.isdir(batch_dir):
        return _no_folder(batch_dir)
    if from_file is not None:
        score, problem = _score_from(from_file)
        if problem is not None:
            print("packleader: error: " + problem, file=sys.stderr)
            return 2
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


def run_review(batch_dir, real, edge, from_file=None, member=None, round_n=None):
    if not os.path.isdir(batch_dir):
        return _no_folder(batch_dir)
    if from_file is not None:
        if edge is not None:
            print(
                "packleader: error: --edge cannot be used with --from",
                file=sys.stderr,
            )
            return 2
        real, edge, problem = _counts_from(from_file)
        if problem is not None:
            print("packleader: error: " + problem, file=sys.stderr)
            return 2
    if edge is None:
        edge = 0
    if real < 0 or edge < 0:
        print(
            "packleader: error: --real and --edge must be 0 or more",
            file=sys.stderr,
        )
        return 2
    try:
        data = state.load(batch_dir)
    except (state.StateError, OSError) as exc:
        print("packleader: error: %s" % exc, file=sys.stderr)
        return 2
    target = None
    if not data.get("members") and member is None and round_n is None:
        target = None
    else:
        try:
            member, n, rnd = rounds.resolve(data, batch_dir, member, round_n)
        except rounds.RoundError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
        steps = rnd.get("steps", {})
        if not isinstance(steps, dict):
            steps = {}
        commit = steps.get("commit")
        if not (
            isinstance(commit, dict)
            and isinstance(commit.get("sha"), str)
            and commit.get("sha") != ""
        ):
            print(
                "packleader: error: round %d of member %s is not committed; review a committed round"
                % (n, member),
                file=sys.stderr,
            )
            return 2
        target = (member, n)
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
    if target is not None:
        member, n = target
        state.set_step(
            data, member, n, "review",
            real=real, edge=edge, decision=found["decision"],
        )
        if found["decision"] == "done":
            state.set_step(data, member, n, "triage", edge=edge)
        else:
            rnd = rounds.find_round(data, member, n)
            if isinstance(rnd, dict):
                steps = rnd.get("steps")
                if isinstance(steps, dict):
                    steps.pop("triage", None)
        try:
            state.save(batch_dir, data)
            state.write_tracker(batch_dir, data)
        except OSError as exc:
            print(
                "pl drive review: cannot save the batch state: %s"
                % (exc.strerror or exc),
                file=sys.stderr,
            )
            return 2
        if found["decision"] == "done":
            print(
                "state: recorded review and triage for member %s round %s"
                % (member, n)
            )
        else:
            print(
                "state: recorded review for member %s round %s"
                % (member, n)
            )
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


def _score_from(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError as exc:
        return (None, "cannot read the judge output %s: %s" % (path, exc.strerror or exc))
    lines = re.findall(r"^RESULT: .*$", text, re.M)
    if not lines:
        return (None, "no RESULT line in %s" % path)
    last = lines[-1]
    match = re.match(r"RESULT: (?:ok|accepted|fail judge) (-?\d+)\b", last)
    if match is None:
        return (None, "the judge gave no score (%s); judge again" % last.strip())
    return (max(1, min(10, int(match.group(1)))), None)


def _counts_from(path):
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except OSError as exc:
        return (None, None, "cannot read the review result %s: %s" % (path, exc.strerror or exc))
    except ValueError:
        return (None, None, "cannot read the review result %s: %s" % (path, "not valid JSON"))
    findings = payload.get("findings") if isinstance(payload, dict) else None
    if not isinstance(findings, list):
        return (None, None, "cannot read the review result %s: %s" % (path, "no findings list"))
    real = 0
    edge = 0
    for item in findings:
        if not isinstance(item, dict):
            continue
        if str(item.get("severity", "")).lower() in ("critical", "major"):
            real += 1
        else:
            edge += 1
    return (real, edge, None)
