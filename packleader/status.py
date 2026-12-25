"""`pl status` data for the Done/Ongoing/Left footer (BL-37)."""

from __future__ import annotations

import dataclasses
import re
import time
from pathlib import Path

from . import jobs
from .pipeline import state


SEEN_NAME = ".status_seen"
DONE_LIMIT = 20
LEFT_LIMIT = 5
LEFT_PREFIX = "- [ ] "
STALL_MIN = 10


def _quiet_min(jobs_dir, job_id, started, now) -> int:
    try:
        mtime = (Path(jobs_dir) / (job_id + ".out")).stat().st_mtime
    except OSError:
        mtime = None
    if mtime is not None and mtime > started:
        base = mtime
    else:
        base = started
    delta = now - base
    if delta <= 0:
        return 0
    return int(delta // 60)


def _mirror_quiet_min(jobs_dir, job_id, now) -> object:
    try:
        mtime = (Path(jobs_dir) / (job_id + ".out")).stat().st_mtime
    except OSError:
        return None
    return max(0, int((now - mtime) // 60))


def _tag_of(job_id: str) -> str:
    parts = job_id.split("-", 2)
    if len(parts) == 3:
        return parts[2]
    return ""


def _read_seen(seen_path: Path) -> set:
    try:
        text = seen_path.read_text(encoding="utf-8")
    except OSError:
        return set()
    seen = set()
    for line in text.splitlines():
        line = line.strip()
        if line:
            seen.add(line)
    return seen


def read_left(backlog, by_priority=False) -> list:
    """Return the Left lines for a backlog file.

    The first LEFT_LIMIT lines starting with LEFT_PREFIX, each cut to
    100 characters after the prefix; unreadable -> a one-item
    "left: cannot read ..." list. Never raises.
    """
    try:
        with open(backlog, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return ["left: cannot read %s" % backlog]
    if by_priority:
        found = [
            line for line in text.splitlines() if line.startswith(LEFT_PREFIX)
        ]

        def _priority_rank(line):
            match = re.search(r"\|\s*P([0-3])\s*\|", line)
            if match:
                return int(match.group(1))
            return 4

        found.sort(key=_priority_rank)
        return [line[len(LEFT_PREFIX):][:100] for line in found[:LEFT_LIMIT]]
    left: list = []
    for line in text.splitlines():
        if line.startswith(LEFT_PREFIX):
            left.append(line[len(LEFT_PREFIX):][:100])
            if len(left) >= LEFT_LIMIT:
                break
    return left


def _round_entry(batch, member, rnd) -> dict:
    current = rnd.get("steps")
    if not isinstance(current, dict):
        current = {}
    chosen = state.latest_step(current)
    if chosen is None:
        latest = "-"
        outcome = None
    else:
        latest = chosen[0]
        if isinstance(chosen[1], dict):
            outcome = chosen[1].get("outcome")
        else:
            outcome = None
    return {
        "batch": batch,
        "member": member,
        "round": rnd.get("n"),
        "step": latest,
        "outcome": outcome,
    }


def collect(root, peek=False, backlog=None) -> dict:
    """Gather status data; never raises for unknown jobs or a bad backlog."""
    jobs_dir = jobs._jobs_dir(root)
    try:
        names = sorted(
            path.stem
            for path in jobs_dir.glob("*.json")
            if path.is_file()
        )
    except OSError:
        names = []
    done_all: list = []
    ongoing: list = []
    states: dict = {}
    for _host, found in jobs.states(root, names):
        states.update(found)
    for job_id in names:
        name, rc, detail = dataclasses.astuple(states[job_id])
        data = jobs._read_json(jobs_dir, job_id)
        argv = data.get("argv", [])
        if not isinstance(argv, list):
            argv = []
        try:
            started = float(data.get("started", 0.0))
        except (TypeError, ValueError):
            started = 0.0
        host = data.get("host")
        if host is None:
            host = None
        item = {
            "id": job_id,
            "tag": _tag_of(job_id),
            "state": name,
            "rc": rc,
            "detail": detail,
            "started": started,
            "argv": list(argv),
            "host": host,
        }
        if name == "RUNNING" and host is None:
            quiet_min = _quiet_min(jobs_dir, job_id, started, time.time())
            if quiet_min >= STALL_MIN:
                for _name, _size, changed in jobs.inner_activity(root, job_id):
                    quiet_min = min(quiet_min, max(0, int((time.time() - changed) // 60)))
            item["quiet_min"] = quiet_min
            item["stalled"] = quiet_min >= STALL_MIN
        elif name == "RUNNING":
            quiet_min = _mirror_quiet_min(jobs_dir, job_id, time.time())
            item["quiet_min"] = quiet_min
            item["stalled"] = quiet_min is not None and quiet_min >= STALL_MIN
        else:
            item["quiet_min"] = None
            item["stalled"] = False
        if name in ("RUNNING", "UNKNOWN"):
            ongoing.append(item)
        else:
            done_all.append(item)
    ongoing.sort(key=lambda item: item["id"])
    done_all.sort(key=lambda item: item["id"])
    seen_path = jobs_dir / SEEN_NAME
    seen = _read_seen(seen_path)
    current_ids = set(names)
    unreported = [item for item in done_all if item["id"] not in seen]
    if len(unreported) > DONE_LIMIT:
        done = unreported[-DONE_LIMIT:]
        older = len(unreported) - DONE_LIMIT
    else:
        done = unreported
        older = 0
    if not peek:
        keep = {job_id for job_id in seen if job_id in current_ids}
        for item in unreported:
            keep.add(item["id"])
        try:
            seen_path.write_text(
                "".join(job_id + "\n" for job_id in sorted(keep)),
                encoding="utf-8",
            )
        except OSError:
            pass
    show_left = backlog is not None
    left: list = []
    if backlog is not None:
        left = read_left(backlog)
    rounds: list = []
    older_rounds: list = []
    try:
        names = sorted(
            path.name
            for path in (Path(root) / "audit").iterdir()
            if path.is_dir()
        )
    except OSError:
        names = []
    for name in names:
        try:
            found = state.load(Path(root) / "audit" / name)
        except (state.StateError, OSError):
            continue
        members = found.get("members")
        if not isinstance(members, dict):
            continue
        for member_id in sorted(members):
            if not isinstance(members[member_id], dict):
                continue
            best = state.last_round(found, member_id)
            if best is None:
                continue
            rounds.append(_round_entry(name, member_id, best))
            history = members[member_id].get("rounds")
            if isinstance(history, list):
                past = []
                for rnd in history:
                    if not isinstance(rnd, dict):
                        continue
                    num = rnd.get("n")
                    if not isinstance(num, int) or isinstance(num, bool):
                        continue
                    if num == best.get("n"):
                        continue
                    past.append(rnd)
                past.sort(key=lambda item: item.get("n"))
                for rnd in past:
                    older_rounds.append(
                        _round_entry(name, member_id, rnd)
                    )
    return {
        "done": done,
        "ongoing": ongoing,
        "left": left,
        "done_older": older,
        "show_left": show_left,
        "rounds": rounds,
        "older_rounds": older_rounds,
    }


def render(data: dict) -> str:
    """Render collected data as the Done/Ongoing/Left text blocks."""
    lines: list = []
    lines.append("Done:")
    done = data.get("done", [])
    if done:
        for item in done:
            rc = item["rc"] if item["rc"] is not None else "-"
            line = "%s %s rc=%s" % (item["id"], item["state"], rc)
            if item["detail"]:
                line += " %s" % item["detail"]
            lines.append("  " + line)
    else:
        lines.append("  none")
    older = data.get("done_older", 0)
    if older:
        lines.append("  (+%d older)" % older)
    lines.append("Ongoing:")
    ongoing = data.get("ongoing", [])
    if ongoing:
        for item in ongoing:
            hhmm = time.strftime(
                "%H:%M", time.localtime(item["started"])
            )
            argv_text = " ".join(str(part) for part in item["argv"])[:60]
            line = "%s %s since %s %s" % (
                item["id"], item["state"], hhmm, argv_text,
            )
            if item["host"] is not None:
                line += " host %s" % item["host"]
            if item["detail"]:
                line += " %s" % item["detail"]
            if item.get("stalled"):
                line += " quiet %d min, check it" % item["quiet_min"]
            lines.append("  " + line)
    else:
        lines.append("  none")
    rounds = data.get("rounds", [])
    if rounds:
        lines.append("Rounds:")
        for entry in rounds:
            line = "  %s %s r%s %s" % (
                entry["batch"], entry["member"],
                entry["round"], entry["step"],
            )
            if entry.get("outcome") is not None:
                line += " %s" % entry["outcome"]
            lines.append(line)
    if data.get("older_rounds"):
        lines.append("Older rounds:")
        for entry in data["older_rounds"]:
            line = "  %s %s r%s %s" % (
                entry["batch"], entry["member"],
                entry["round"], entry["step"],
            )
            if entry.get("outcome") is not None:
                line += " %s" % entry["outcome"]
            lines.append(line)
    if data.get("show_left"):
        lines.append("Left:")
        left = data.get("left", [])
        if left:
            for entry in left:
                lines.append("  " + entry)
        else:
            lines.append("  none")
    return "\n".join(lines)
