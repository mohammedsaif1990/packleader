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
import sys
import tempfile
import time
import urllib.request

from . import net

BUSY_RE = re.compile(
    r"packleader\._jobrun"
    r"|\b(pl|packleader)(\.exe)?\"?\s+(wait|watch)\b"
    r"|-m\s+packleader\b"
    r"|^\s*\"(?:[^\"]*[\\/])?(?:pl|packleader)(?:\.exe)?\""
    r"|^\s*(?:\S*[\\/])?(?:pl|packleader)(?:\.exe)?(?:\s|$)"
    r"|[\\/]tools[\\/]packleader[\\/]"
    r"|\brh(\.exe)?\"?\s+review\b",
    re.IGNORECASE,
)

LIST_PS = (
    'Get-CimInstance Win32_Process | ForEach-Object { '
    '"$($_.ProcessId)`t$($_.ParentProcessId)`t$($_.CommandLine)" }'
)


class UpgradeError(Exception):
    """Raised when the check cannot complete (for example PyPI unreachable)."""


RECHECK_S = 3  # seconds between two looks at the processes
RECHECKS = 3  # looks after the first one


def busy(own_pids) -> list[str]:
    """Return one line per running process that would break an upgrade; [] only when a look finds none.

    Hooks (`pl nag`, `pl guard-sleep`) end after about a second, so a process counts when two looks in a
    row see it. When every look finds other processes, the last look counts.
    """
    seen = _busy_now(own_pids)
    for _ in range(RECHECKS):
        if not any(line[:1].isdigit() for line in seen):
            break
        time.sleep(RECHECK_S)
        now = _busy_now(own_pids)
        stay = [line for line in now if line in seen or not line[:1].isdigit()]
        seen = now
        if stay:
            return stay
    return seen


def _busy_now(own_pids) -> list[str]:
    """Return one line per running process that would break an upgrade, in one look.

    Every pl or packleader process and every rh review counts, except own_pids and their parents.
    """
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
                ["ps", "-eo", "pid=,ppid=,args="],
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
    parsed: list[tuple[int, str]] = []
    parent: dict[int, int] = {}
    for raw in output.splitlines():
        if "Get-CimInstance" in raw:
            continue
        if os.name == "nt":
            if "\t" in raw:
                fields = raw.split("\t", 2)
                if len(fields) < 3:
                    continue
                pid_s = fields[0].strip()
                ppid_s = fields[1].strip()
                cmd = fields[2].strip()
            else:
                parts = raw.strip().split(None, 2)
                if len(parts) < 3:
                    continue
                pid_s = parts[0].strip()
                ppid_s = parts[1].strip()
                cmd = parts[2].strip()
        else:
            stripped = raw.strip()
            if not stripped:
                continue
            parts = stripped.split(None, 2)
            if len(parts) < 3:
                continue
            pid_s = parts[0].strip()
            ppid_s = parts[1].strip()
            cmd = parts[2].strip()
        try:
            pid = int(pid_s)
            ppid = int(ppid_s)
        except ValueError:
            continue
        parent[pid] = ppid
        parsed.append((pid, cmd))
    skip = set(own)
    for start in list(own):
        nxt = parent.get(start)
        for _ in range(64):
            if nxt is None or nxt == 0 or nxt in skip:
                break
            skip.add(nxt)
            nxt = parent.get(nxt)
    for pid, cmd in parsed:
        if pid in skip:
            continue
        if not cmd:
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


def latest(pkg: str, timeout: float = 20) -> str:
    """Return the latest version of pkg on PyPI."""
    url = "https://pypi.org/pypi/%s/json" % pkg
    try:
        payload = json.loads(net.read_url(url, timeout).decode("utf-8"))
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
        payload = json.loads(net.read_url(req, 20).decode("utf-8"))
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


POLL_S = 30
RETRY_WAIT_S = 30  # seconds to wait before the --no-cache --force retry of a failed install
HANDOFF_EXES = ("pl.exe", "packleader.exe")  # the hand-off installs nothing while one of these runs
QUIET_POLLS = 110  # looks, about 3 seconds apart (some 5 minutes), before the hand-off gives up


def wait_ready(own_pids, pkg: str, version: str, minutes: int = 0) -> tuple[list[str], bool]:
    """Look, for at most `minutes`, until nothing is busy and the index has version.

    Return the busy lines and whether the index has version (False while busy: not looked up then).
    """
    start = time.monotonic()
    prev = None
    while True:
        lines = busy(own_pids)
        ready = not lines and in_index(pkg, version)
        if ready or minutes <= 0 or time.monotonic() >= start + minutes * 60:
            return lines, ready
        state = "busy" if lines else "index"
        if state != prev:
            print("waiting: %s" % state, flush=True)
        prev = state
        time.sleep(POLL_S)


def installed(tool: str) -> str:
    """Return the installed version of tool, or "unknown" when not found."""
    if tool == "packleader":
        from . import __version__
        return __version__
    try:
        rh = shutil.which("rh")
        if rh is None:
            return "unknown"
        if os.name == "nt":
            vr = subprocess.run(
                [rh, "--version"],
                capture_output=True,
                text=True,
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        else:
            vr = subprocess.run(
                [rh, "--version"],
                capture_output=True,
                text=True,
            )
        if vr.returncode == 0 and (vr.stdout or "").strip():
            return (vr.stdout or "").strip().splitlines()[0].strip()
    except OSError:
        return "unknown"
    return "unknown"


def _uv_run(argv: list[str], extra: dict | None = None):
    """Run one uv argv, capturing output as text; `extra` are more environment variables."""
    env = dict(os.environ, **(extra or {}))
    env.setdefault("UV_HTTP_TIMEOUT", "180")
    if os.name == "nt":
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(
                subprocess, "CREATE_NO_WINDOW", 0x08000000),
            env=env,
        )
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def tool_python(pkg: str, prefix: str | None = None) -> str | None:
    """The base Python of pkg's uv tool env, found next to ours; None when this pl is not a uv tool.

    Passed as --python it makes uv update the env in place. Without it uv picks its own preferred
    Python and, when that differs, deletes the whole env, which fails while anything runs from it.
    """
    own = prefix or sys.prefix
    if not os.path.isfile(os.path.join(own, "uv-receipt.toml")):
        return None
    values = {}
    try:
        with open(os.path.join(os.path.dirname(own), pkg, "pyvenv.cfg"), encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.partition("=")
                if sep:
                    values[key.strip()] = value.strip()
    except (OSError, UnicodeError):
        return None
    home = values.get("home")
    if not home:
        return None
    if os.name == "nt":
        path = os.path.join(home, "python.exe")
    else:
        minor = ".".join(values.get("version_info", "").split(".")[:2])
        path = os.path.join(home, "python" + minor)
    return path if os.path.isfile(path) else None


def install_argvs(uv: str, pkg: str, version: str, python: str | None = None) -> tuple[list, list, list]:
    """The first install, the retry and the last attempt.

    The last one is the plain --force: uv can rebuild a half-removed env only when it is allowed
    to use its cache (--refresh and --no-cache make it run the env's Python, which cannot start),
    and it may pick another Python when the new version needs one.
    """
    spec = "%s==%s" % (pkg, version)
    keep = ["--python", python] if python else []
    return (
        [uv, "tool", "install", "--refresh"] + keep + [spec],
        [uv, "tool", "install", "--no-cache", "--force"] + keep + [spec],
        [uv, "tool", "install", "--force", spec],
    )


def install(uv: str, pkg: str, version: str, python: str | None = None) -> tuple[int, list[str]]:
    """Run the foreground uv install with the pyvenv repair and two more attempts; print nothing."""
    install_argv, retry_argv, plain_argv = install_argvs(uv, pkg, version, python)
    result = _uv_run(install_argv)
    combined = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0 and "No pyvenv.cfg" in combined:
        _uv_run([uv, "tool", "uninstall", pkg])
        result = _uv_run(install_argv)
    if result.returncode != 0:
        time.sleep(RETRY_WAIT_S)
        result = _uv_run(retry_argv)
    if result.returncode != 0:
        result = _uv_run(plain_argv)
    text = (result.stdout or "") + "\n" + (result.stderr or "")
    tail = [line for line in text.splitlines() if line.strip()][-20:]
    return (result.returncode, tail)


def _quote_cmd_arg(value: str) -> str:
    """Quote one cmd argv element; refuse values cmd cannot pass through."""
    text = value if isinstance(value, str) else str(value)
    for bad in ('"', "%", "\r", "\n"):
        if bad in text:
            raise UpgradeError("unsupported character in upgrade path")
    return '"%s"' % text


def recover_command(pkg: str, version: str) -> str:
    """The command that rebuilds a broken tool env by hand."""
    return "uv tool install --force %s==%s" % (pkg, version)


def repaired(recover, installed_version) -> bool:
    """True when the version a failed install was after is installed now.

    `recover` is the log's recover command; only one that ends in ==X.Y.Z
    names a version. The running tool being that version or newer means the
    tool was rebuilt since the log was written.
    """
    found = re.search(r"==(\d+(?:\.\d+)*)$", recover or "")
    have = re.match(r"\d+(?:\.\d+)*$", installed_version or "")
    if not found or not have:
        return False
    return [int(x) for x in installed_version.split(".")] >= [int(x) for x in found[1].split(".")]


def _quiet_lines(exes, polls: int) -> list[str]:
    """The :plquiet routine: exit 0 once no process of exes runs, 1 after polls looks."""
    lines = [":plquiet", "set PLQ=0", ":plquietlook"]
    for exe in exes:
        lines.append(
            '"%SystemRoot%\\System32\\tasklist.exe" /fi "IMAGENAME eq ' + exe
            + '" /nh | "%SystemRoot%\\System32\\find.exe" /i "' + exe + '" >nul')
        lines.append("if not errorlevel 1 goto plquietwait")
    lines.append("exit /b 0")
    lines.append(":plquietwait")
    lines.append("if %PLQ% GEQ " + ("%d" % int(polls)) + " exit /b 1")
    lines.append("set /a PLQ+=1")
    lines.append('"%SystemRoot%\\System32\\PING.EXE" -n 2 127.0.0.1 >nul')
    lines.append("goto plquietlook")
    return lines


def handoff_script(uv: str, pkg: str, version: str, pids, log_path: str, retry_wait: int = RETRY_WAIT_S,
                   python: str | None = None, exes=HANDOFF_EXES, quiet_polls: int = QUIET_POLLS) -> str:
    """Build the Windows hand-off .cmd text (CRLF) that installs after exit."""
    for _bad in ("&", "|", "<", ">", "^", "(", ")"):
        if _bad in pkg or _bad in version:
            raise UpgradeError("unsupported character in upgrade version")
    install_argv, retry_argv, plain_argv = install_argvs(uv, pkg, version, python)
    repair_argv = [uv, "tool", "uninstall", pkg]
    install_cmd = " ".join(_quote_cmd_arg(arg) for arg in install_argv)
    repair_cmd = " ".join(_quote_cmd_arg(arg) for arg in repair_argv)
    retry_cmd = " ".join(_quote_cmd_arg(arg) for arg in retry_argv)
    plain_cmd = " ".join(_quote_cmd_arg(arg) for arg in plain_argv)
    log_q = _quote_cmd_arg(log_path)
    lines = ["@echo off", "if not defined UV_HTTP_TIMEOUT set UV_HTTP_TIMEOUT=180"]
    for pid in pids:
        tag = "%d" % int(pid)
        lines.append("set PLW=0")
        lines.append(":plwait_" + tag)
        lines.append(
            '"%SystemRoot%\\System32\\tasklist.exe" /fi "PID eq ' + tag
            + '" /nh | "%SystemRoot%\\System32\\find.exe" " '
            + tag + ' " >nul')
        lines.append("if errorlevel 1 goto pldone_" + tag)
        lines.append("if %PLW% GEQ 120 goto pldone_" + tag)
        lines.append("set /a PLW+=1")
        lines.append('"%SystemRoot%\\System32\\PING.EXE" -n 2 127.0.0.1 >nul')
        lines.append("goto plwait_" + tag)
        lines.append(":pldone_" + tag)
    lines.append("call :plquiet")
    lines.append("if errorlevel 1 goto plnotquiet")
    lines.append("call " + install_cmd + " >> " + log_q + " 2>&1")
    lines.append("set PLRC=%errorlevel%")
    lines.append("if %PLRC% NEQ 0 goto plpyvenv")
    lines.append("goto plinstalled")
    lines.append(":plpyvenv")
    lines.append(
        '"%SystemRoot%\\System32\\findstr.exe" /c:"No pyvenv.cfg" '
        + log_q + " >nul")
    lines.append("if errorlevel 1 goto plretry")
    lines.append("call :plquiet")
    lines.append("if errorlevel 1 goto plstillrunning")
    lines.append("call " + repair_cmd + " >> " + log_q + " 2>&1")
    lines.append("call " + install_cmd + " >> " + log_q + " 2>&1")
    lines.append("set PLRC=%errorlevel%")
    lines.append("if %PLRC% EQU 0 goto plinstalled")
    lines.append(":plretry")
    lines.append(
        ">> " + log_q + " echo retry: install failed, waiting "
        + ("%d" % int(retry_wait))
        + " s, then once more with --no-cache --force")
    pause = ('"%SystemRoot%\\System32\\PING.EXE" -n '
             + ("%d" % (int(retry_wait) + 1)) + " 127.0.0.1 >nul")
    lines.append(pause)
    lines.append("call :plquiet")
    lines.append("if errorlevel 1 goto plstillrunning")
    lines.append("call " + retry_cmd + " >> " + log_q + " 2>&1")
    lines.append("set PLRC=%errorlevel%")
    lines.append("if %PLRC% EQU 0 goto plinstalled")
    lines.append(pause)
    lines.append("call :plquiet")
    lines.append("if errorlevel 1 goto plstillrunning")
    lines.append("call " + plain_cmd + " >> " + log_q + " 2>&1")
    lines.append("set PLRC=%errorlevel%")
    lines.append("goto plinstalled")
    running = " or ".join(exes) or "pl"
    lines.append(":plnotquiet")
    lines.append(">> " + log_q + " echo busy: " + running + " still running, nothing installed")
    lines.append(">> " + log_q + " echo recover: pl upgrade install")
    lines.append("set PLRC=1")
    lines.append("goto plexit")
    lines.append(":plstillrunning")
    lines.append(">> " + log_q + " echo busy: " + running + " still running, giving up")
    lines.append("set PLRC=1")
    lines.append(":plinstalled")
    lines.append("if %PLRC% NEQ 0 >> " + log_q + " echo recover: " + recover_command(pkg, version))
    lines.append(":plexit")
    lines.append(">> " + log_q + " echo exit=%PLRC%")
    lines.append("exit /b 0")
    lines.extend(_quiet_lines(exes, quiet_polls))
    return "\r\n".join(lines) + "\r\n"


def handoff_paths() -> tuple[str, str]:
    """Name the hand-off script and log in the system temp dir."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    base = os.path.join(
        tempfile.gettempdir(), "packleader-upgrade-%s" % stamp)
    return (base + ".cmd", base + ".log")


def last_handoff() -> tuple[str, int | None] | None:
    """The newest hand-off log in the temp dir and its last exit code (None while it has none); None when there is no log."""
    folder = tempfile.gettempdir()
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    names = [
        name for name in names
        if name.startswith("packleader-upgrade-") and name.endswith(".log")
    ]
    if not names:
        return None
    name = max(names)
    path = os.path.join(folder, name)
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return (path, None)
    code = None
    for line in lines:
        match = re.match(r"^exit=(-?\d+)\s*$", line.strip())
        if match:
            code = int(match.group(1))
    if code is None:
        return (path, None)
    return (path, code)


def handoff_recover(path: str) -> str | None:
    """The recover command logged in a hand-off log, or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return None
    found = None
    for line in lines:
        text = line.strip()
        if text.startswith("recover: "):
            found = text[len("recover: "):].strip()
    return found


def start_handoff(script_text: str, script_path: str):
    """Write the hand-off script and start it detached; return the process."""
    with open(script_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(script_text)
    cmd = ["cmd", "/v:off", "/c", script_path]
    flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    )
    devnull = subprocess.DEVNULL
    try:
        return subprocess.Popen(
            cmd,
            stdin=devnull,
            stdout=devnull,
            stderr=devnull,
            creationflags=flags,
        )
    except OSError:
        return subprocess.Popen(
            cmd,
            stdin=devnull,
            stdout=devnull,
            stderr=devnull,
            creationflags=(
                flags & ~getattr(
                    subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
            ),
        )
