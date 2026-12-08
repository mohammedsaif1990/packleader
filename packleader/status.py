"""`pl status` data for the Done/Ongoing/Left footer (BL-37)."""

from __future__ import annotations

import time
from pathlib import Path

from . import jobs


SEEN_NAME = ".status_seen"
DONE_LIMIT = 20
LEFT_LIMIT = 5
LEFT_PREFIX = "- [ ] "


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


def read_left(backlog) -> list:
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
    left: list = []
    for line in text.splitlines():
        if line.startswith(LEFT_PREFIX):
            left.append(line[len(LEFT_PREFIX):][:100])
            if len(left) >= LEFT_LIMIT:
                break
    return left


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
    for job_id in names:
        try:
            current = jobs.state(root, job_id)
            name = current.name
            rc = current.rc
            detail = current.detail
        except jobs.JobError as exc:
            name = "UNKNOWN"
            rc = None
            detail = str(exc)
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
    return {
        "done": done,
        "ongoing": ongoing,
        "left": left,
        "done_older": older,
        "show_left": show_left,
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
            lines.append("  " + line)
    else:
        lines.append("  none")
    if data.get("show_left"):
        lines.append("Left:")
        left = data.get("left", [])
        if left:
            for entry in left:
                lines.append("  " + entry)
        else:
            lines.append("  none")
    return "\n".join(lines)
