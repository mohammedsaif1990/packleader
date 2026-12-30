"""SSH/SCP transport to a Windows host (B6a-2a).

The host work dir is always ``.packleader\\jobs`` relative to the ssh login
dir. This module never knows or stores an absolute remote path: scp paths are
``<alias>:.packleader/jobs/<name>`` (relative, so scp resolves them against
the login dir), and scripts that need their own dir use ``$d``.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time

from packleader.jobs import JobError

_REMOTE_JOBS = ".packleader/jobs"

_ENSURE_DIR_CMD = (
    'powershell -NoProfile -Command '
    '"New-Item -ItemType Directory -Force -Path .packleader\\jobs | Out-Null"'
)

# Over ssh a Windows host cuts a command at about 8190 characters.
_CMD_LIMIT = 8000
# A longer script goes over standard input, as one line: the host never sees the end of the input,
# and a line of about 46000 characters does not arrive.
_STDIN_LIMIT = 30000
_RUN_STDIN = "& ([ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadLine()))))"

_CONNECT_RETRY_WAITS = (5, 10, 30, 60)
_CONNECT_FAIL_RE = re.compile(r"^ssh: connect to host \S+ port \d+: (Connection timed out|Connection refused|Network is unreachable|No route to host|Operation timed out)|^ssh: Could not resolve hostname |Connection timed out during banner exchange", re.IGNORECASE)
_REFUSED_RE = re.compile(r"^(?:(?:kex|ssh)_exchange_identification|banner exchange): ", re.MULTILINE)
_LOST_RETRY_WAITS = (2, 5, 15)
_LOST_RE = re.compile(r"Connection reset|Connection (?:to \S+ )?closed|closed by remote host|Broken pipe|lost connection|not responding", re.IGNORECASE)


class LostConnection(JobError):
    """The connection dropped while the command ran; it may have run on the host."""


def ask(call):
    """Return ``call()``; when the connection drops, call it again. Only for a call that may run twice."""
    for wait in _LOST_RETRY_WAITS:
        try:
            return call()
        except LostConnection:
            time.sleep(wait)
    return call()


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


def _run(alias: str, argv: list, input=None, limit_s=None) -> str:
    """Run *argv*, apply banner/error rules, return filtered stdout text.

    With *limit_s* the command gets that many seconds and one try.
    """
    for attempt in range(len(_CONNECT_RETRY_WAITS) + 1):
        if input is not None:
            try:
                completed = subprocess.run(
                    argv,
                    capture_output=True,
                    input=input.encode("utf-8"),
                    timeout=limit_s,
                )
            except subprocess.TimeoutExpired:
                raise JobError("ssh %s: no answer in time" % alias)
            except OSError as exc:
                raise JobError("ssh %s: %s" % (alias, exc))
            stdout = completed.stdout.decode("utf-8", errors="replace")
            stderr = completed.stderr.decode("utf-8", errors="replace")
        else:
            try:
                completed = subprocess.run(
                    argv,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    input=input,
                    timeout=limit_s,
                )
            except subprocess.TimeoutExpired:
                raise JobError("ssh %s: no answer in time" % alias)
            except OSError as exc:
                raise JobError("ssh %s: %s" % (alias, exc))
            stdout = completed.stdout
            stderr = completed.stderr
        err_lines = [
            line for line in stderr.splitlines() if not line.startswith("** ")
        ]
        message = ""
        for line in reversed(err_lines):
            stripped = line.strip()
            if stripped:
                message = stripped
                break
        joined = "\n".join(err_lines)
        if limit_s is None and completed.returncode == 255 and (_CONNECT_FAIL_RE.search(message) or _REFUSED_RE.search(joined)):
            if attempt < len(_CONNECT_RETRY_WAITS):
                time.sleep(_CONNECT_RETRY_WAITS[attempt])
                continue
            raise JobError("ssh %s: %s (could not connect in %d tries; nothing ran on the host)" % (alias, message, attempt + 1))
        break
    if completed.returncode != 0:
        if (completed.returncode == 255 and _LOST_RE.search(message)) or (completed.returncode == 1 and message == "lost connection"):
            raise LostConnection("ssh %s: %s (the connection was lost; the command may have run on the host)" % (alias, message))
        if message:
            raise JobError("ssh %s: %s" % (alias, message))
        raise JobError("ssh %s: rc %d" % (alias, completed.returncode))
    out_lines = [
        line for line in stdout.splitlines() if not line.startswith("** ")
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


def _ps_command(script: str) -> str:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return "powershell -NoProfile -NonInteractive -EncodedCommand " + encoded


def run_ps(alias: str, text: str, host_dir=None, limit_s=None) -> str:
    """Run PowerShell *text* on the host, return its stdout.

    A text too long for the host's command line goes over standard input.
    """
    if host_dir is None:
        d_line = "$d = Join-Path (Get-Location).Path '.packleader\\jobs'\n"
    else:
        d_line = "$d = '%s'\n" % str(host_dir).replace("/", "\\")
    full = (
        "$ProgressPreference = 'SilentlyContinue'\n"
        + d_line
        + text
    )
    data = "\r\n".join(full.splitlines()) + "\r\n"
    cmd = _ps_command(data)
    script = None
    if len(cmd) > _CMD_LIMIT:
        cmd = _ps_command(_RUN_STDIN)
        script = base64.b64encode(data.encode("utf-8")).decode("ascii") + "\n"
        if len(script) > _STDIN_LIMIT:
            raise JobError(
                "ssh %s: remote command too long (%d chars)" % (alias, len(script))
            )
    ssh = ssh_argv() + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        alias,
        cmd,
    ]
    return _run(alias, ssh, input=script, limit_s=limit_s).rstrip()


def fetch(alias: str, name: str, local_path, host_dir=None, keep_time=False) -> None:
    """Copy remote ``<name>`` over *local_path* (one scp call)."""
    if host_dir is None:
        remote = "%s:%s/%s" % (alias, _REMOTE_JOBS, name)
    else:
        remote = "%s:%s/%s" % (alias, str(host_dir).replace("\\", "/"), name)
    argv = scp_argv() + (["-p"] if keep_time else []) + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        remote,
        str(local_path),
    ]
    ask(lambda: _run(alias, argv))


def _cmd_arg(arg: str) -> str:
    if arg == "" or any(ch in arg for ch in " \t&|^<>!()"):
        extra = len(arg) - len(arg.rstrip("\\"))
        return '"' + arg + "\\" * extra + '"'
    return arg


def start(alias, job_id, argv, cwd, host_dir=None) -> int:
    """Start a remote job body and return the remote pid (D3)."""
    for element in argv:
        for ch in element:
            if ch == '"' or ch == "\n" or ch == "\r" or ord(ch) > 127:
                raise JobError("unsupported character in remote command: %s" % ch)
    if len(argv) > 0 and argv[0].startswith("'"):
        raise JobError("unsupported character in remote command: '")
    if cwd is not None:
        for ch in cwd:
            if ch in '"%' or ch == "\n" or ch == "\r" or ord(ch) > 127:
                raise JobError("unsupported character in remote command: %s" % ch)
    cmdline = " ".join(_cmd_arg(a) for a in argv).replace("%", "%%")
    if cwd is None:
        cd_line = 'cd /d "%USERPROFILE%"'
    else:
        cd_line = 'cd /d "%s"' % cwd
    # The command runs in a cmd of its own: a .cmd or .bat named without `call` never gives
    # control back, and neither does `exit`, so the exit code would never be written.
    body_lines = [
        "@echo off",
        'if "%~1"=="run" goto run',
        'cmd /d /v:off /s /c ""%%~f0" run" > "%%~dp0%s.out" 2>&1' % job_id,
        '> "%%~dp0%s.rc" echo %%ERRORLEVEL%%' % job_id,
        '> "%%~dp0%s.done" echo done' % job_id,
        "exit /b",
        ":run",
        cd_line,
        cmdline,
    ]
    script_lines = [
        "New-Item -ItemType Directory -Force -Path $d | Out-Null",
        "$body = @'",
    ] + body_lines + [
        "'@",
        '$bodyPath = Join-Path $d "%s.cmd"' % job_id,
        '$outPath = Join-Path $d "%s.out"' % job_id,
        "[IO.File]::WriteAllText($bodyPath, $body, [Text.Encoding]::ASCII)",
        "[IO.File]::WriteAllText($outPath, '')",
        "$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow = [uint16]0}",
        '$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine="cmd /v:off /c ""$d\\%s.cmd"""; CurrentDirectory=$d; ProcessStartupInformation=$si}' % job_id,
        'if ($r.ReturnValue -eq 0) { Write-Output ("PID=" + $r.ProcessId) } else { Write-Output ("ERR=" + $r.ReturnValue) }',
    ]
    out = run_ps(alias, "\n".join(script_lines), host_dir=host_dir)
    if out.startswith("PID="):
        try:
            return int(out[4:].strip())
        except ValueError:
            raise JobError("ssh %s: bad start reply" % alias)
    if out.startswith("ERR="):
        raise JobError("cannot start on %s: rc %s" % (alias, out[4:].strip()))
    raise JobError("ssh %s: bad start reply" % alias)


def state(alias, job_id, pid, host_dir=None):
    """Read the remote job state for *pid* (D4)."""
    from packleader.jobs import JobState
    script = "\n".join(
        [
            "$alive = 0",
            "if (Get-Process -Id %d -ErrorAction SilentlyContinue) { $alive = 1 }" % pid,
            "if ($alive -eq 1) {",
            "$c = (Get-CimInstance Win32_Process -Filter 'ProcessId=%d' -ErrorAction SilentlyContinue).CommandLine" % pid,
            "if ($c -and -not $c.TrimEnd().TrimEnd('\"').EndsWith('\\%s.cmd')) { $alive = 2 }" % job_id,
            "}",
            '$donePath = Join-Path $d "%s.done"' % job_id,
            '$rcPath = Join-Path $d "%s.rc"' % job_id,
            "if (Test-Path -LiteralPath $donePath) { $done = 1 } else { $done = 0 }",
            '$rc = "-"',
            'if (Test-Path -LiteralPath $rcPath) { $t = ([IO.File]::ReadAllText($rcPath)).Trim(); if ($t -ne "") { $rc = $t } }',
            'Write-Output ("STATE {0} {1} {2}" -f $done, $rc, $alive)',
        ]
    )
    out = ask(lambda: run_ps(alias, script, host_dir=host_dir))
    parts = out.split()
    if len(parts) != 4 or parts[0] != "STATE":
        raise JobError("ssh %s: bad state reply" % alias)
    _, done_s, rc_s, alive_s = parts
    if done_s not in ("0", "1") or alive_s not in ("0", "1", "2"):
        raise JobError("ssh %s: bad state reply" % alias)
    if done_s == "1":
        try:
            rc = int(rc_s)
        except (TypeError, ValueError):
            return JobState("DIED", None, "bad rc file")
        return JobState("DONE", rc, "")
    if alive_s == "1":
        return JobState("RUNNING", None, "")
    return JobState("DIED", None, "pid reused" if alive_s == "2" else "no process")


def read_states(alias, text, pairs) -> dict:
    """Return {job id: JobState} for each (job id, pid) of *pairs* from a host's answer.

    The answer has a line `LIVE <pid> <job id>` per process, a line `DONE <job id> <rc>` per finished job and a last
    line `END`. A process of no job has `?` for the id; one whose command line cannot be read has no id and counts as
    the job's.
    """
    from packleader.jobs import JobState

    lines = [line.split(None, 2) for line in text.splitlines() if line.strip()]
    if not lines or lines[-1] != ["END"]:
        raise JobError("ssh %s: bad state reply" % alias)
    live = {}
    for parts in lines:
        if parts[0] == "LIVE":
            live.setdefault(parts[1], set()).update(parts[2:])
    done = {parts[1]: parts[2] for parts in lines if parts[0] == "DONE" and len(parts) == 3}
    found = {}
    for job_id, pid in pairs:
        if job_id in done:
            try:
                found[job_id] = JobState("DONE", int(done[job_id]), "")
            except ValueError:
                found[job_id] = JobState("DIED", None, "bad rc file")
        elif str(pid) in live:
            owners = live[str(pid)]
            if not owners or job_id in owners:
                found[job_id] = JobState("RUNNING", None, "")
            else:
                found[job_id] = JobState("DIED", None, "pid reused")
        else:
            found[job_id] = JobState("DIED", None, "no process")
    return found


def states(alias, pairs, host_dir=None, limit_s=None) -> dict:
    """Read the state of each (job id, pid) of *pairs* with one call; return {job id: JobState}."""
    script = "\n".join(
        [
            "$own = @{}",
            "Get-CimInstance Win32_Process -Property ProcessId, CommandLine -ErrorAction SilentlyContinue | ForEach-Object {",
            "if ($_.CommandLine -match '\\\\([^\\\\\"\\s]+)\\.cmd\"?\\s*$') { $own[[int]$_.ProcessId] = ' ' + $Matches[1] }",
            "elseif ($_.CommandLine) { $own[[int]$_.ProcessId] = ' ?' } }",
            'Get-Process | ForEach-Object { [Console]::WriteLine("LIVE " + $_.Id + $own[$_.Id]) }',
            "if (Test-Path -LiteralPath $d) { foreach ($f in [IO.Directory]::GetFiles($d, '*.done')) {",
            "$rc = '-'; $rcPath = [IO.Path]::ChangeExtension($f, '.rc')",
            "if (Test-Path -LiteralPath $rcPath) { $t = ([IO.File]::ReadAllText($rcPath)).Trim(); if ($t -ne '') { $rc = $t } }",
            '[Console]::WriteLine("DONE " + [IO.Path]::GetFileNameWithoutExtension($f) + " " + $rc)',
            "} }",
            '[Console]::WriteLine("END")',
        ]
    )
    return read_states(alias, run_ps(alias, script, host_dir=host_dir, limit_s=limit_s), pairs)


def stop(alias, job_id, pid, host_dir=None) -> bool:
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
    out = run_ps(alias, script, host_dir=host_dir).strip()
    if out == "STOPPED":
        return True
    if out == "ALIVE":
        raise JobError(
            "could not stop job %s on %s: pid %d still running" % (job_id, alias, pid)
        )
    raise JobError("ssh %s: bad stop reply" % alias)


def fetch_out(alias, job_id, local_path, host_dir=None) -> None:
    """Copy the remote ``<id>.out`` over *local_path* (D6)."""
    fetch(alias, job_id + ".out", local_path, host_dir=host_dir, keep_time=True)
