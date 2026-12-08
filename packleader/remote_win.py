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


def start(alias, job_id, argv, cwd) -> int:
    """Start a remote job body and return the remote pid (D3)."""
    for element in argv:
        for ch in element:
            if ch in '"&|^<>!' or ch == "\n" or ch == "\r" or ord(ch) > 127:
                raise JobError("unsupported character in remote command: %s" % ch)
    if len(argv) > 0 and argv[0].startswith("'"):
        raise JobError("unsupported character in remote command: '")
    if cwd is not None:
        for ch in cwd:
            if ch in '"%' or ch == "\n" or ch == "\r" or ord(ch) > 127:
                raise JobError("unsupported character in remote command: %s" % ch)
    cmdline = subprocess.list2cmdline(list(argv)).replace("%", "%%")
    if cwd is None:
        cd_line = 'cd /d "%USERPROFILE%"'
    else:
        cd_line = 'cd /d "%s"' % cwd
    body_lines = [
        "@echo off",
        cd_line,
        '%s > "%%~dp0%s.out" 2>&1' % (cmdline, job_id),
        '> "%%~dp0%s.rc" echo %%ERRORLEVEL%%' % job_id,
        '> "%%~dp0%s.done" echo done' % job_id,
    ]
    script_lines = ["$body = @'"] + body_lines + [
        "'@",
        '$bodyPath = Join-Path $PSScriptRoot "%s.cmd"' % job_id,
        '$outPath = Join-Path $PSScriptRoot "%s.out"' % job_id,
        "[IO.File]::WriteAllText($bodyPath, $body, [Text.Encoding]::ASCII)",
        "[IO.File]::WriteAllText($outPath, '')",
        '$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine="cmd /c ""$PSScriptRoot\\%s.cmd"""; CurrentDirectory=$PSScriptRoot}' % job_id,
        'if ($r.ReturnValue -eq 0) { Write-Output ("PID=" + $r.ProcessId) } else { Write-Output ("ERR=" + $r.ReturnValue) }',
    ]
    out = run_ps(alias, "\n".join(script_lines))
    if out.startswith("PID="):
        try:
            return int(out[4:].strip())
        except ValueError:
            raise JobError("ssh %s: bad start reply" % alias)
    if out.startswith("ERR="):
        raise JobError("cannot start on %s: rc %s" % (alias, out[4:].strip()))
    raise JobError("ssh %s: bad start reply" % alias)


def state(alias, job_id, pid):
    """Read the remote job state for *pid* (D4)."""
    from packleader.jobs import JobState
    script = "\n".join(
        [
            '$donePath = Join-Path $PSScriptRoot "%s.done"' % job_id,
            '$rcPath = Join-Path $PSScriptRoot "%s.rc"' % job_id,
            "if (Test-Path -LiteralPath $donePath) { $done = 1 } else { $done = 0 }",
            '$rc = "-"',
            'if (Test-Path -LiteralPath $rcPath) { $t = ([IO.File]::ReadAllText($rcPath)).Trim(); if ($t -ne "") { $rc = $t } }',
            "$alive = 0",
            "if (Get-Process -Id %d -ErrorAction SilentlyContinue) { $alive = 1 }" % pid,
            'Write-Output ("STATE {0} {1} {2}" -f $done, $rc, $alive)',
        ]
    )
    out = run_ps(alias, script)
    parts = out.split()
    if len(parts) != 4 or parts[0] != "STATE":
        raise JobError("ssh %s: bad state reply" % alias)
    _, done_s, rc_s, alive_s = parts
    if done_s not in ("0", "1") or alive_s not in ("0", "1"):
        raise JobError("ssh %s: bad state reply" % alias)
    if done_s == "1":
        try:
            rc = int(rc_s)
        except (TypeError, ValueError):
            return JobState("DIED", None, "bad rc file")
        return JobState("DONE", rc, "")
    if alive_s == "1":
        return JobState("RUNNING", None, "")
    return JobState("DIED", None, "no process")


def stop(alias, job_id, pid) -> bool:
    """Kill the remote *pid* and wait up to 5 s for it to go (D5)."""
    script = "\n".join(
        [
            "taskkill /T /F /PID %d | Out-Null" % pid,
            "$deadline = (Get-Date) + (New-TimeSpan -Seconds 5)",
            "while ((Get-Date) -lt $deadline) {",
            "if (-not (Get-Process -Id %d -ErrorAction SilentlyContinue)) { break }" % pid,
            "Start-Sleep -Milliseconds 200",
            "}",
            'if (Get-Process -Id %d -ErrorAction SilentlyContinue) { Write-Output "ALIVE" } else { Write-Output "STOPPED" }' % pid,
        ]
    )
    out = run_ps(alias, script).strip()
    if out == "STOPPED":
        return True
    if out == "ALIVE":
        raise JobError(
            "could not stop job %s on %s: pid %d still running" % (job_id, alias, pid)
        )
    raise JobError("ssh %s: bad stop reply" % alias)


def fetch_out(alias, job_id, local_path) -> None:
    """Copy the remote ``<id>.out`` over *local_path* (D6)."""
    fetch(alias, job_id + ".out", local_path)
