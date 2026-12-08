"""SSH/SCP transport to a Windows host (B6a-1a).

The host work dir is always ``.packleader\\jobs`` relative to the ssh login
dir. This module never knows or stores an absolute remote path: scp paths are
``<alias>:.packleader/jobs/<name>`` (relative, so scp resolves them against
the login dir), and scripts that need their own dir use ``$PSScriptRoot``.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import tempfile

from packleader.jobs import JobError

_REMOTE_JOBS = ".packleader/jobs"

_ENSURE_DIR_CMD = (
    'powershell -NoProfile -Command '
    '"New-Item -ItemType Directory -Force -Path .packleader\\jobs | Out-Null"'
)

_SELF_DELETE_LINE = "Remove-Item -LiteralPath $PSCommandPath"


def _program_argv(var_name: str, default: str) -> list:
    raw = os.environ.get(var_name)
    if raw is None:
        return [default]
    try:
        value = json.loads(raw)
    except ValueError:
        raise JobError("%s must be a JSON list of strings" % var_name)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise JobError("%s must be a JSON list of strings" % var_name)
    return list(value)


def ssh_argv() -> list:
    """Return the ssh program argv (``["ssh"]`` by default)."""
    return _program_argv("PACKLEADER_SSH", "ssh")


def scp_argv() -> list:
    """Return the scp program argv (``["scp"]`` by default)."""
    return _program_argv("PACKLEADER_SCP", "scp")


def _run(alias: str, argv: list) -> str:
    """Run *argv*, apply banner/error rules, return filtered stdout text."""
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise JobError("ssh %s: %s" % (alias, exc))
    err_lines = [
        line for line in completed.stderr.splitlines() if not line.startswith("** ")
    ]
    if completed.returncode != 0:
        message = ""
        for line in reversed(err_lines):
            stripped = line.strip()
            if stripped:
                message = stripped
                break
        if message:
            raise JobError("ssh %s: %s" % (alias, message))
        raise JobError("ssh %s: rc %d" % (alias, completed.returncode))
    out_lines = [
        line for line in completed.stdout.splitlines() if not line.startswith("** ")
    ]
    return "\n".join(out_lines)


def ensure_dir(alias: str) -> None:
    """Create the fixed remote work dir (idempotent)."""
    argv = ssh_argv() + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        alias,
        _ENSURE_DIR_CMD,
    ]
    _run(alias, argv)


def run_ps(alias: str, text: str) -> str:
    """Run PowerShell *text* on the host by script file, return its stdout."""
    ensure_dir(alias)
    hexpart = secrets.token_hex(4)
    remote = "%s/s-%s.ps1" % (_REMOTE_JOBS, hexpart)
    lines = text.splitlines()
    lines.append(_SELF_DELETE_LINE)
    data = "\r\n".join(lines) + "\r\n"
    fd, tmp_path = tempfile.mkstemp(suffix=".ps1")
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
            handle.write(data)
        scp = scp_argv() + [
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=20",
            tmp_path,
            "%s:%s" % (alias, remote),
        ]
        _run(alias, scp)
        ssh = ssh_argv() + [
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=20",
            alias,
            "powershell -NoProfile -ExecutionPolicy Bypass -File %s"
            % remote.replace("/", "\\"),
        ]
        return _run(alias, ssh).rstrip()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def fetch(alias: str, name: str, local_path) -> None:
    """Copy remote ``<name>`` over *local_path* (one scp call)."""
    argv = scp_argv() + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        "%s:%s/%s" % (alias, _REMOTE_JOBS, name),
        str(local_path),
    ]
    _run(alias, argv)
