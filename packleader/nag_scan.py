"""OS-scheduled idle-session scan (`pl nag scan`, `pl nag schedule`) (BL-39)."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

from . import nag as _nag
from . import status as _status


IDLE_DEFAULT = 30
MAX_AGE_DEFAULT = 24
CWD_LINES = 200
NEXT_CHARS = 80

NOTIFY_TITLE = "Packleader: idle session with open backlog"

_CRON_TAG = "# packleader-nag-scan"

_BALLOON_PS = (
    "Add-Type -AssemblyName System.Windows.Forms; "
    "Add-Type -AssemblyName System.Drawing; "
    "$_nag_icon = New-Object System.Windows.Forms.NotifyIcon; "
    "$_nag_icon.Icon = [System.Drawing.SystemIcons]::Information; "
    "$_nag_icon.Visible = $true; "
    "$_nag_icon.ShowBalloonTip(10000, $env:PL_NAG_TITLE, $env:PL_NAG_TEXT, 'Info'); "
    "Start-Sleep -Seconds 11; "
    "$_nag_icon.Dispose()"
)


def _platform():
    return sys.platform


def _non_negative_int(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("must be an integer of 0 or more")
    if number < 0:
        raise argparse.ArgumentTypeError("must be an integer of 0 or more")
    return number


def _positive_int(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("must be an integer of 1 or more")
    if number < 1:
        raise argparse.ArgumentTypeError("must be an integer of 1 or more")
    return number


def _session_cwd(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for index, line in enumerate(handle):
                if index >= CWD_LINES:
                    break
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                cwd = record.get("cwd")
                if isinstance(cwd, str) and cwd != "":
                    return cwd
    except OSError:
        return None
    except Exception:
        return None
    return None


def _candidates(home, idle_minutes, max_age_hours, now=None):
    if now is None:
        now = time.time()
    base = Path(home)
    projects = base / ".claude" / "projects"
    try:
        entries = sorted(projects.iterdir())
    except OSError:
        return []
    idle_floor = idle_minutes * 60
    idle_ceiling = max_age_hours * 3600
    found = []
    for project_dir in entries:
        try:
            is_dir = project_dir.is_dir()
        except OSError:
            continue
        if not is_dir:
            continue
        try:
            files = sorted(project_dir.iterdir())
        except OSError:
            continue
        for transcript in files:
            try:
                if not transcript.is_file() or transcript.suffix != ".jsonl":
                    continue
            except OSError:
                continue
            try:
                mtime = transcript.stat().st_mtime
            except OSError:
                continue
            age = now - mtime
            if age < idle_floor or age > idle_ceiling:
                continue
            cwd = _session_cwd(str(transcript))
            if cwd is None:
                continue
            backlog_env = os.environ.get("PACKLEADER_BACKLOG")
            if backlog_env:
                backlog_path = backlog_env
            else:
                backlog_path = os.path.join(cwd, "BACKLOG.md")
            if not os.path.exists(backlog_path):
                continue
            left = _status.read_left(backlog_path, by_priority=True)
            if not left or left[0].startswith("left: cannot read"):
                continue
            try:
                has_jobs = (Path(cwd) / ".packleader" / "jobs").is_dir()
            except OSError:
                has_jobs = False
            if has_jobs:
                try:
                    collected = _status.collect(cwd, peek=True)
                except Exception:
                    continue
                moving = [
                    item
                    for item in (collected.get("ongoing") or [])
                    if not item.get("stalled")
                ]
                if moving:
                    continue
            try:
                pending = _nag._pending_tasks(str(transcript), now=now)
            except Exception:
                pending = 0
            if pending != 0:
                continue
            try:
                with open(backlog_path, encoding="utf-8", errors="replace") as handle:
                    total = sum(
                        1
                        for line in handle.read().splitlines()
                        if line.startswith(_status.LEFT_PREFIX)
                    )
            except OSError:
                continue
            minutes = int(age // 60)
            project = project_dir.name
            found.append(
                {
                    "key": "%s/%s" % (project, transcript.name),
                    "project": project,
                    "minutes": minutes,
                    "open": total,
                    "next": left[0][:NEXT_CHARS],
                    "path": str(transcript),
                    "mtime": float(mtime),
                }
            )
    return found


def _lines(candidates):
    ordered = sorted(candidates, key=lambda item: (-item["minutes"], item["project"], item["key"]))
    if not ordered:
        return ["NONE"]
    return [
        "IDLE %s %dm open=%d next=%s"
        % (item["project"], item["minutes"], item["open"], item["next"])
        for item in ordered
    ]


def notify(title, text):
    try:
        platform = _platform()
    except Exception as exc:
        print("nag scan: notify failed: %s" % exc, file=sys.stderr)
        return
    try:
        if platform == "win32":
            env = dict(os.environ)
            env["PL_NAG_TITLE"] = title
            env["PL_NAG_TEXT"] = text
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", _BALLOON_PS],
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        elif platform == "darwin":
            result = subprocess.run(
                [
                    "osascript",
                    "-e",
                    "on run argv",
                    "-e",
                    "display notification (item 2 of argv) with title (item 1 of argv)",
                    "-e",
                    "end run",
                    title,
                    text,
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        elif platform == "linux":
            result = subprocess.run(
                ["notify-send", title, text],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        else:
            print("nag scan: notify unsupported on %s" % platform, file=sys.stderr)
            return
    except OSError as exc:
        print("nag scan: notify failed: %s" % exc, file=sys.stderr)
        return
    except subprocess.TimeoutExpired as exc:
        print("nag scan: notify failed: %s" % exc, file=sys.stderr)
        return
    except Exception as exc:
        print("nag scan: notify failed: %s" % exc, file=sys.stderr)
        return
    try:
        code = result.returncode
    except Exception as exc:
        print("nag scan: notify failed: %s" % exc, file=sys.stderr)
        return
    if code != 0:
        detail = ""
        try:
            detail = (result.stderr or "").strip()
        except Exception:
            detail = ""
        if detail:
            print("nag scan: notify failed: exit %d: %s" % (code, detail), file=sys.stderr)
        else:
            print("nag scan: notify failed: exit %d" % code, file=sys.stderr)


def _load_state(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    notified = data.get("notified")
    if not isinstance(notified, dict):
        return {}
    clean = {}
    for key, value in notified.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            clean[key] = float(value)
    return clean


def _save_state(path, notified):
    try:
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise exc
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"notified": notified}, handle)
            handle.write("\n")
    except Exception as exc:
        print("nag scan: state not saved: %s" % exc, file=sys.stderr)


def run_scan(home=None, idle_minutes=IDLE_DEFAULT, max_age_hours=MAX_AGE_DEFAULT, notify=False, now=None, out=None):
    if out is None:
        out = sys.stdout
    base = Path.home() if home is None else Path(home)
    if now is None:
        now = time.time()
    if os.environ.get("PACKLEADER_NO_NAG") == "1":
        out.write("NONE\n")
        return 0
    candidates = _candidates(base, idle_minutes, max_age_hours, now)
    for line in _lines(candidates):
        out.write(line + "\n")
    if notify:
        state_path = base / ".packleader" / "nag_scan.json"
        stored = _load_state(state_path)
        fresh = [item for item in candidates if stored.get(item["key"]) != item["mtime"]]
        if fresh:
            ordered = sorted(fresh, key=lambda item: (-item["minutes"], item["project"], item["key"]))
            first = ordered[0]
            text = ("%d idle session(s); next: %s" % (len(ordered), first["next"]))[:120]
            globals()["notify"](NOTIFY_TITLE, text)
            _save_state(state_path, {item["key"]: item["mtime"] for item in candidates})
    return 0


def _scheduled_cmd():
    """The command the OS runs; on Windows with `pythonw.exe` when it is there, so no window opens."""
    python = sys.executable
    if _platform() == "win32":
        windowless = Path(python).with_name("pythonw.exe")
        if windowless.is_file():
            python = str(windowless)
    return [python, "-m", "packleader", "nag", "scan", "--notify"]


def _run_os(argv, stdin_text=None):
    if _platform() == "win32":
        rendered = subprocess.list2cmdline(argv)
    else:
        rendered = shlex.join(argv)
    print("$ %s" % rendered)
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        input=stdin_text,
    )


def _cron_lines(text):
    if not text:
        return []
    return text.splitlines()


def _cron_table(text, add_line):
    kept = [line for line in _cron_lines(text) if not line.rstrip().endswith(_CRON_TAG)]
    if add_line is not None:
        kept.append(add_line)
    return kept


def _cron_line():
    return "*/30 * * * * " + shlex.join(_scheduled_cmd()) + "  " + _CRON_TAG


def schedule(action, out=None):
    if out is None:
        out = sys.stdout
    platform = _platform()
    if platform == "win32":
        if action == "install":
            cmd = _scheduled_cmd()
            target = '"%s" %s' % (cmd[0], " ".join(cmd[1:]))
            argv = [
                "schtasks",
                "/Create",
                "/SC",
                "MINUTE",
                "/MO",
                "30",
                "/TN",
                "PackleaderNagScan",
                "/TR",
                target,
                "/F",
            ]
            result = _run_os(argv)
            if result.returncode == 0:
                return 0
            if result.stderr:
                print(result.stderr, file=sys.stderr)
            return 1
        if action == "remove":
            argv = ["schtasks", "/Delete", "/TN", "PackleaderNagScan", "/F"]
            result = _run_os(argv)
            if result.returncode == 0:
                return 0
            err = result.stderr or ""
            if "cannot find" in err or "does not exist" in err or "ERROR" in err:
                out.write("not installed\n")
                return 0
            if err:
                print(err, file=sys.stderr)
            return 1
        if action == "show":
            argv = ["schtasks", "/Query", "/TN", "PackleaderNagScan"]
            result = _run_os(argv)
            if result.returncode == 0:
                out.write("installed\n")
            else:
                out.write("not installed\n")
            return 0
        print("nag schedule: unsupported on %s" % platform, file=sys.stderr)
        return 1
    if platform in ("linux", "darwin"):
        if action == "install":
            result = _run_os(["crontab", "-l"])
            if result.returncode == 0:
                table_text = result.stdout or ""
            elif not (result.stdout or "").strip():
                table_text = ""
            else:
                if result.stderr:
                    print(result.stderr, file=sys.stderr)
                return 1
            lines = _cron_table(table_text, _cron_line())
            new_text = "\n".join(lines) + "\n" if lines else ""
            written = _run_os(["crontab", "-"], stdin_text=new_text)
            if written.returncode == 0:
                return 0
            if written.stderr:
                print(written.stderr, file=sys.stderr)
            return 1
        if action == "remove":
            result = _run_os(["crontab", "-l"])
            if result.returncode == 0:
                table_text = result.stdout or ""
            elif not (result.stdout or "").strip():
                table_text = ""
            else:
                if result.stderr:
                    print(result.stderr, file=sys.stderr)
                return 1
            tagged = [line for line in _cron_lines(table_text) if line.rstrip().endswith(_CRON_TAG)]
            if not tagged:
                out.write("not installed\n")
                return 0
            lines = _cron_table(table_text, None)
            new_text = "\n".join(lines) + "\n" if lines else ""
            written = _run_os(["crontab", "-"], stdin_text=new_text)
            if written.returncode == 0:
                return 0
            if written.stderr:
                print(written.stderr, file=sys.stderr)
            return 1
        if action == "show":
            result = _run_os(["crontab", "-l"])
            if result.returncode != 0 and not (result.stdout or "").strip():
                out.write("not installed\n")
                return 0
            tagged = [line for line in _cron_lines(result.stdout or "") if line.rstrip().endswith(_CRON_TAG)]
            if tagged:
                for line in tagged:
                    out.write(line + "\n")
            else:
                out.write("not installed\n")
            return 0
        print("nag schedule: unsupported on %s" % platform, file=sys.stderr)
        return 1
    print("nag schedule: unsupported on %s" % platform, file=sys.stderr)
    return 1
