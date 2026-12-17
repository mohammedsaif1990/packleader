"""`pl tokens`: token use per day and project from Claude Code transcripts (BL-68)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import guard_sleep as _guard_sleep

_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CWD_SPLIT_RE = re.compile(r"[/\\]+")
_SLEEP_NAMES = ("Bash", "PowerShell")


def _int_field(usage, name) -> int:
    try:
        value = usage.get(name)
    except AttributeError:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _round_half_up(total: int, calls: int) -> int:
    if not calls:
        return 0
    negative = total < 0
    dividend, divisor = abs(total), abs(calls)
    quotient, rest = divmod(dividend, divisor)
    if 2 * rest >= divisor:
        quotient += 1
    return -quotient if negative else quotient


def _label_of(record, path: Path) -> str:
    cwd = record.get("cwd")
    if isinstance(cwd, str) and cwd != "":
        parts = [part for part in _CWD_SPLIT_RE.split(cwd) if part != ""]
        if parts:
            return parts[-1]
    return path.parent.name


def _fmt(date, project, calls, avg, peak, output, sleeps) -> str:
    return "%-10s  %-20s  %6s  %8s  %9s  %9s  %7s" % (
        date,
        ("%s" % project)[:20],
        calls,
        avg,
        peak,
        output,
        sleeps,
    )


def _thousands(value: int) -> str:
    return "%.1fk" % (value / 1000)


def collect(base, days=7, project=None, today=None) -> dict:
    """Gather per-day per-project call stats from transcripts under `base`."""
    if today is None:
        today = datetime.now(timezone.utc).date()
    since = today - timedelta(days=days - 1)
    since_iso = since.isoformat()
    today_iso = today.isoformat()
    since_ts = datetime(
        since.year, since.month, since.day, tzinfo=timezone.utc
    ).timestamp()
    wanted = project.lower() if isinstance(project, str) else None

    calls: dict = {}
    sleep_counts: dict = {}
    sleeps: list = []
    seen_blocks: set = set()

    try:
        files = sorted(Path(base).rglob("*.jsonl"))
    except OSError:
        files = []
    for path in files:
        try:
            if path.stat().st_mtime < since_ts:
                continue
        except OSError:
            continue
        try:
            handle = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            file_label = None
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if file_label is None:
                    cwd = record.get("cwd")
                    if isinstance(cwd, str) and cwd != "":
                        file_label = _label_of(record, path)
                if record.get("type") != "assistant":
                    continue
                message = record.get("message")
                if not isinstance(message, dict):
                    continue
                timestamp = record.get("timestamp")
                if not isinstance(timestamp, str) or len(timestamp) < 10:
                    continue
                day = timestamp[:10]
                if not _DAY_RE.fullmatch(day):
                    continue
                if day < since_iso or day > today_iso:
                    continue
                label = file_label if file_label is not None else _label_of(record, path)
                if wanted is not None and wanted not in label.lower():
                    continue
                mid = message.get("id")
                request_id = record.get("requestId")
                uuid = record.get("uuid")
                if isinstance(mid, str) and mid != "":
                    key = mid
                elif isinstance(request_id, str) and request_id != "":
                    key = request_id
                elif isinstance(uuid, str) and uuid != "":
                    key = uuid
                else:
                    key = None
                usage = message.get("usage")
                if not isinstance(usage, dict):
                    usage = {}
                context = (
                    _int_field(usage, "input_tokens")
                    + _int_field(usage, "cache_creation_input_tokens")
                    + _int_field(usage, "cache_read_input_tokens")
                )
                output = _int_field(usage, "output_tokens")
                if key is not None:
                    if key in calls:
                        entry = calls[key]
                        if context > entry[2]:
                            entry[2] = context
                        if output > entry[3]:
                            entry[3] = output
                    else:
                        calls[key] = [day, label, context, output]
                content = message.get("content")
                if isinstance(content, list):
                    for block in content:
                        if not isinstance(block, dict):
                            continue
                        if block.get("type") != "tool_use":
                            continue
                        if block.get("name") not in _SLEEP_NAMES:
                            continue
                        block_input = block.get("input")
                        if not isinstance(block_input, dict):
                            continue
                        command = block_input.get("command")
                        if not isinstance(command, str):
                            continue
                        longest = _guard_sleep.longest_sleep(command)
                        if longest is None or longest < _guard_sleep.LIMIT_S:
                            continue
                        block_id = block.get("id")
                        if isinstance(block_id, str):
                            if block_id in seen_blocks:
                                continue
                            seen_blocks.add(block_id)
                        sleep_counts[(day, label)] = (
                            sleep_counts.get((day, label), 0) + 1
                        )
                        text = command.split("\n")[0].strip()[:80]
                        sleeps.append(
                            {
                                "date": day,
                                "project": label,
                                "seconds": longest,
                                "command": text,
                            }
                        )

    groups: dict = {}
    for day, label, context, output in calls.values():
        group = groups.get((day, label))
        if group is None:
            group = groups[(day, label)] = [0, 0, 0, 0]
        group[0] += 1
        group[1] += context
        if context > group[2]:
            group[2] = context
        group[3] += output

    rows = []
    for day, label in sorted(set(groups) | set(sleep_counts)):
        if (day, label) in groups:
            n_calls, sum_ctx, peak, sum_out = groups[(day, label)]
            avg = _round_half_up(sum_ctx, n_calls)
        else:
            n_calls, avg, peak, sum_out = 0, 0, 0, 0
        rows.append(
            {
                "date": day,
                "project": label,
                "calls": n_calls,
                "avg_context": avg,
                "peak_context": peak,
                "output_tokens": sum_out,
                "sleep_calls": sleep_counts.get((day, label), 0),
            }
        )

    total_calls = sum(row["calls"] for row in rows)
    total_context = sum(
        entry[2] for entry in calls.values()
    )
    total = {
        "calls": total_calls,
        "avg_context": _round_half_up(total_context, total_calls),
        "peak_context": max(
            [entry[2] for entry in calls.values()] + [0]
        ),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "sleep_calls": sum(row["sleep_calls"] for row in rows),
    }
    return {
        "since": since_iso,
        "today": today_iso,
        "base": str(base),
        "rows": rows,
        "total": total,
        "sleeps": sleeps,
    }


def render(data) -> str:
    """Render collected data as an aligned table."""
    header = _fmt(
        "date", "project", "calls", "avg ctx", "peak ctx", "output", "sleeps"
    )
    rows = data.get("rows") or []
    if not rows:
        return "no assistant calls from %s to %s under %s" % (
            data.get("since"),
            data.get("today"),
            data.get("base", ""),
        )
    lines = [header]
    for row in rows:
        lines.append(
            _fmt(
                row["date"],
                row["project"],
                row["calls"],
                _thousands(row["avg_context"]),
                _thousands(row["peak_context"]),
                _thousands(row["output_tokens"]),
                row["sleep_calls"],
            )
        )
    total = data["total"]
    lines.append(
        _fmt(
            "total",
            "",
            total["calls"],
            _thousands(total["avg_context"]),
            _thousands(total["peak_context"]),
            _thousands(total["output_tokens"]),
            total["sleep_calls"],
        )
    )
    return "\n".join(lines)
