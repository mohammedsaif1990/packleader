"""Check whether it is safe to upgrade now (BL-30c-1, round 1).

Only the check; the install with a safe hand-off is BL-30c-2.
Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request

BUSY_RE = re.compile(
    r"packleader\._jobrun"
    r"|\b(pl|packleader)(\.exe)?\"?\s+(wait|watch)\b"
    r"|-m\s+packleader\s+(wait|watch)\b"
    r"|\brh(\.exe)?\"?\s+review\b"
)

LIST_PS = (
    'Get-CimInstance Win32_Process | ForEach-Object { '
    '"$($_.ProcessId)`t$($_.CommandLine)" }'
)


class UpgradeError(Exception):
    """Raised when the check cannot complete (for example PyPI unreachable)."""


def busy(own_pids) -> list[str]:
    """Return one line per running process that would break an upgrade."""
    own = set(own_pids or ())
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-Command", LIST_PS],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        else:
            result = subprocess.run(
                ["ps", "-eo", "pid=,args="],
                capture_output=True,
                text=True,
            )
    except OSError as exc:
        return ["?  cannot list processes: %s" % exc]
    if result.returncode != 0:
        err = result.stderr if isinstance(result.stderr, str) else ""
        reason = err.strip() or ("exit %d" % result.returncode)
        return ["?  cannot list processes: %s" % reason]
    entries: list[str] = []
    output = result.stdout or ""
    for raw in output.splitlines():
        if "Get-CimInstance" in raw:
            continue
        if os.name == "nt":
            if "\t" in raw:
                pid_s, _, cmd = raw.partition("\t")
                pid_s = pid_s.strip()
                cmd = cmd.strip()
            else:
                parts = raw.strip().split(None, 1)
                if len(parts) != 2:
                    continue
                pid_s, cmd = parts[0].strip(), parts[1].strip()
            if not cmd:
                continue
        else:
            stripped = raw.strip()
            if not stripped:
                continue
            parts = stripped.split(None, 1)
            if len(parts) != 2:
                continue
            pid_s, cmd = parts[0].strip(), parts[1].strip()
            if not cmd:
                continue
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        if pid in own:
            continue
        if not BUSY_RE.search(cmd):
            continue
        entries.append("%d %s" % (pid, cmd[:120]))
    try:
        rh = shutil.which("rh")
    except OSError:
        rh = None
    if rh:
        try:
            if os.name == "nt":
                rr = subprocess.run(
                    [rh, "running"],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(
                        subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
            else:
                rr = subprocess.run(
                    [rh, "running"],
                    capture_output=True,
                    text=True,
                )
        except OSError:
            rr = None
        if rr is not None and rr.returncode == 1:
            entries.append("rh: a review or distillation is running")
    return entries


def latest(pkg: str) -> str:
    """Return the latest version of pkg on PyPI."""
    url = "https://pypi.org/pypi/%s/json" % pkg
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["info"]["version"]
    except (OSError, ValueError) as exc:
        raise UpgradeError("pypi: %s" % exc)
    except (KeyError, TypeError, AttributeError) as exc:
        raise UpgradeError("pypi: %s" % exc)


def in_index(pkg: str, version: str) -> bool:
    """Return True when version's files are visible in the PyPI simple index."""
    url = "https://pypi.org/simple/%s/" % pkg
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.pypi.simple.v1+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise UpgradeError("pypi: %s" % exc)
    try:
        files = payload.get("files", [])
    except AttributeError as exc:
        raise UpgradeError("pypi: %s" % exc)
    needle_mid = "-%s-" % version
    needle_end = "-%s.tar.gz" % version
    for entry in files:
        try:
            name = entry.get("filename", "")
        except AttributeError:
            continue
        if not isinstance(name, str):
            continue
        if needle_mid in name or needle_end in name:
            return True
    return False
