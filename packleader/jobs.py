"""Detached local jobs, state reads and watch events (B2)."""

from __future__ import annotations

import ctypes
import dataclasses
import glob
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from . import winjob


class JobError(RuntimeError):
    pass


@dataclasses.dataclass(frozen=True)
class JobState:
    name: str
    rc: int | None
    detail: str


@dataclasses.dataclass(frozen=True)
class Event:
    kind: str
    line: str


FAIL_REGEX = re.compile(
    r"agent loop failed|server_error|usage limit|rate limit|quota|panicked|fatal:|unauthorized",
    re.IGNORECASE,
)

RC_ONLY_RE = re.compile(r"j\d{8}-\d{6}-(?:gate|verify)-")


def _rc_only(job_id) -> bool:
    return RC_ONLY_RE.match(str(job_id)) is not None

EXIT_CODES = {"DONE": 0, "FAILED": 1, "DIED": 2, "SILENT": 3, "APPROVAL": 4, "STOPPED": 5, "LOST": 6}

HOST_LOST_S = 900

HOST_ASK_S = 15

TAIL_LINES = 40

_TAG_RE = re.compile(r"[A-Za-z0-9_.-]{1,40}\Z")

_STARTING_WINDOW_S = 30.0

# set for the command of a job, so that a job it starts can name it as its parent
JOB_ENV = "PACKLEADER_JOB"
# the length of "jYYYYMMDD-HHMMSS" at the start of an id
_STAMP_LEN = 16


def _jobs_dir(root) -> Path:
    path = Path(os.path.abspath(str(root))) / ".packleader" / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    try:
        ignore = path / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
    except OSError:
        pass
    return path


def _check_tag(tag: str) -> None:
    if not _TAG_RE.match(tag):
        raise JobError("bad tag")


def _new_id(jobs_dir: Path, tag: str) -> str:
    stamp = datetime.now().strftime("j%Y%m%d-%H%M%S-") + tag
    candidate = stamp
    suffix = 1
    while (jobs_dir / (candidate + ".json")).exists():
        suffix += 1
        candidate = "%s-%d" % (stamp, suffix)
    return candidate


def _outer_job(jobs_dir: Path) -> str | None:
    """The job of this folder that the current process runs in, or None (BL-198)."""
    name = os.environ.get(JOB_ENV, "")
    return name if name != "" and (jobs_dir / (name + ".json")).is_file() else None


def _resolve_bare(prog, path):
    if "/" in prog or "\\" in prog:
        return prog
    found = shutil.which(prog, path=path)
    return found if found is not None else prog


def _check_posix_host_dir(host_dir: str) -> None:
    text = host_dir if isinstance(host_dir, str) else str(host_dir)
    ok = text.startswith("/")
    if ok:
        for ch in text:
            if ch == "'" or ch == "\x00" or ch == "\r" or ch == "\n" or ord(ch) > 127:
                ok = False
                break
    if not ok:
        raise JobError("unsupported host dir: %s" % host_dir)


def _host_runner(data):
    from packleader import remote_win
    from packleader import remote_posix
    if isinstance(data, dict) and data.get("host_os") == "posix":
        return remote_posix
    return remote_win


def _check_host_dir(host_dir: str) -> None:
    text = host_dir if isinstance(host_dir, str) else str(host_dir)
    ok = (
        len(text) >= 3
        and text[0] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        and text[1] == ":"
        and text[2] in "/\\"
    )
    if ok:
        for ch in text:
            if ch in "'\"%$`\r\n" or ord(ch) > 127:
                ok = False
                break
    if not ok:
        raise JobError("unsupported host dir: %s" % host_dir)


def _start_host(root, argv, cwd, tag, host, env, host_dir=None, host_os=None) -> str:
    from packleader import remote_win
    from packleader import remote_posix
    if env is not None:
        raise JobError("env is not supported for host jobs")
    if host_os not in (None, "windows", "posix"):
        raise JobError("host os must be windows or posix")
    if host_os is None:
        host_os = remote_posix.probe(host)
    if host_os == "posix":
        for element in argv:
            for ch in element:
                if ch == "\x00" or ch == "\r" or ch == "\n":
                    raise JobError("unsupported character in remote command: %s" % repr(ch))
        if cwd is not None:
            for ch in str(cwd):
                if ch == "\x00" or ch == "\r" or ch == "\n":
                    raise JobError("unsupported character in remote command: %s" % repr(ch))
        if host_dir is not None:
            _check_posix_host_dir(host_dir)
        runner = remote_posix
    else:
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
        if host_dir is not None:
            _check_host_dir(host_dir)
        runner = remote_win
    jobs_dir = _jobs_dir(root)
    payload = {
        "argv": list(argv),
        "cwd": None if cwd is None else str(cwd),
        "started": time.time(),
        "host": host,
        "host_dir": host_dir,
        "host_os": host_os,
    }
    outer = _outer_job(jobs_dir)
    if outer is not None:
        payload["parent"] = outer
    base_id = _new_id(jobs_dir, tag)
    job_id = base_id
    for attempt in range(100):
        candidate = base_id if attempt == 0 else "%s-%d" % (base_id, attempt + 1)
        try:
            with open(jobs_dir / (candidate + ".json"), "x", encoding="utf-8") as handle:
                json.dump(payload, handle)
        except FileExistsError:
            continue
        job_id = candidate
        break
    else:
        raise JobError("no free job id")
    try:
        pid = runner.start(host, job_id, list(argv), None if cwd is None else str(cwd), host_dir=host_dir)
    except Exception:
        try:
            (jobs_dir / (job_id + ".json")).unlink()
        except OSError:
            pass
        raise
    try:
        with open(jobs_dir / (job_id + ".pid"), "w", encoding="utf-8") as handle:
            handle.write("%d\n" % pid)
    except Exception as original:
        try:
            runner.stop(host, job_id, pid, host_dir=host_dir)
        except JobError as exc:
            try:
                (jobs_dir / (job_id + ".pid")).unlink()
            except OSError:
                pass
            raise JobError(
                "job start failed: cannot write %s.pid (%s); cleanup stop failed: %s; remote pid %d"
                % (job_id, type(original).__name__, exc, pid)
            ) from original
        try:
            (jobs_dir / (job_id + ".json")).unlink()
        except OSError:
            pass
        try:
            (jobs_dir / (job_id + ".pid")).unlink()
        except OSError:
            pass
        raise
    return job_id


def start(root, argv, cwd=None, tag="job", grace_s=60.0, env=None, host=None, host_dir=None, host_os=None, expect=None) -> str:
    if not argv:
        raise JobError("empty command")
    _check_tag(tag)
    if expect is None:
        pass
    elif isinstance(expect, (list, tuple)):
        for _expect_item in expect:
            if not isinstance(_expect_item, str) or _expect_item == "":
                raise JobError("empty expect path")
        if len(expect) == 0:
            expect = None
    else:
        raise JobError("expect must be a list of paths")
    if expect is not None and host is not None:
        raise JobError("expect needs a local job")
    if host_dir is not None and host is None:
        raise JobError("host_dir needs host")
    if host is not None:
        return _start_host(root, argv, cwd, tag, host, env, host_dir, host_os)
    jobs_dir = _jobs_dir(root)
    root_resolved = Path(str(root)).resolve()
    if cwd is None:
        cwd_path = root_resolved
    else:
        cand = str(cwd)
        if Path(cand).is_absolute():
            cwd_path = Path(cand).resolve()
        else:
            cwd_path = (root_resolved / cand).resolve()
    fixed_argv = list(argv)
    prog = str(fixed_argv[0])
    if "/" in prog or "\\" in prog:
        abs_here = Path(prog).is_absolute() or os.path.isabs(prog)
        if len(prog) >= 2 and prog[1] == ":":
            abs_here = True
        if prog.startswith("\\\\"):
            abs_here = True
        if not abs_here:
            fixed_argv[0] = str(cwd_path / prog)
    parent = str(Path(__file__).resolve().parent.parent)
    run_env = dict(os.environ)
    if env is not None:
        for key, value in dict(env).items():
            if os.name == "nt":
                key = str(key).upper()
            run_env[key] = value
    old_pythonpath = run_env.get("PYTHONPATH")
    if old_pythonpath:
        run_env["PYTHONPATH"] = parent + os.pathsep + old_pythonpath
    else:
        run_env["PYTHONPATH"] = parent
    if os.name == "nt":
        fixed_argv[0] = _resolve_bare(str(fixed_argv[0]), run_env.get("PATH"))
    if os.name == "nt":
        if str(fixed_argv[0]).lower().endswith((".cmd", ".bat")):
            for _ch in str(fixed_argv[0]):
                if _ch in '%"&|<>^':
                    raise JobError(
                        "unsupported character in batch path: %s" % fixed_argv[0]
                    )
    base_id = _new_id(jobs_dir, tag)
    payload = {
        "argv": fixed_argv,
        "cwd": str(cwd_path),
        "started": time.time(),
    }
    if expect is not None:
        payload["expect"] = [str(p) for p in expect]
    outer = _outer_job(jobs_dir)
    if outer is not None:
        payload["parent"] = outer
    job_id = base_id
    for attempt in range(100):
        candidate = base_id if attempt == 0 else "%s-%d" % (base_id, attempt + 1)
        try:
            with open(jobs_dir / (candidate + ".json"), "x", encoding="utf-8") as handle:
                json.dump(payload, handle)
        except FileExistsError:
            continue
        job_id = candidate
        break
    else:
        raise JobError("no free job id")
    cmd = [sys.executable, "-m", "packleader._jobrun", str(jobs_dir), job_id]
    popen_kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": str(jobs_dir),
        "env": run_env,
    }
    proc = None
    if os.name == "nt":
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
        )
        popen_kwargs["creationflags"] = flags
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
        except OSError:
            popen_kwargs["creationflags"] = flags & ~getattr(
                subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0
            )
            try:
                proc = subprocess.Popen(cmd, **popen_kwargs)
            except OSError as exc:
                raise JobError("cannot start: %s" % type(exc).__name__)
    else:
        popen_kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
        except OSError as exc:
            raise JobError("cannot start: %s" % type(exc).__name__)
    assert proc is not None
    if not (jobs_dir / (job_id + ".pid")).exists():
        _write_pid_file(jobs_dir, job_id, proc.pid)
    out_path = jobs_dir / (job_id + ".out")
    deadline = time.time() + grace_s
    while True:
        # Ask for the end first: a short job may write its .out and end between two looks.
        ended = proc.poll()
        if out_path.exists():
            return job_id
        if ended is not None:
            why = "its process ended with rc=%s, no %s.out" % (ended, job_id)
            break
        if time.time() >= deadline:
            why = "no %s.out after %g s" % (job_id, grace_s)
            break
        time.sleep(0.1)
    try:
        stop(root, job_id)
    except JobError as exc:
        raise JobError("job did not start: %s; cleanup stop failed: %s" % (why, exc))
    raise JobError("job did not start: %s" % why)


def _read_json(jobs_dir: Path, job_id: str):
    try:
        with open(jobs_dir / (job_id + ".json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def same_command(root, job_id, argv, cwd) -> bool:
    """Return True when the job was started with this argv and cwd.

    `start` stores the resolved program name of a local job, so that name is not compared.
    """
    data = _read_json(_jobs_dir(root), job_id)
    old, folder = data.get("argv") or [], data.get("cwd")
    if data.get("host"):
        return old == list(argv) and folder == cwd
    if old[1:] != list(argv)[1:] or not folder:
        return False
    return Path(folder).resolve() == Path(cwd).resolve()


def on_host(root, job_id) -> bool:
    """Return True when the job runs on a remote host."""
    return bool(_read_json(_jobs_dir(root), job_id).get("host"))


def _read_int_file(path: Path):
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return (False, None)
    try:
        return (True, int(text))
    except ValueError:
        return (True, None)


def process_start_time(pid):
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return None
            try:
                creation = ctypes.c_ulonglong(0)
                exit_time = ctypes.c_ulonglong(0)
                kernel = ctypes.c_ulonglong(0)
                user = ctypes.c_ulonglong(0)
                ok = kernel32.GetProcessTimes(
                    handle,
                    ctypes.byref(creation),
                    ctypes.byref(exit_time),
                    ctypes.byref(kernel),
                    ctypes.byref(user),
                )
                if not ok:
                    return None
                return creation.value / 1e7 - 11644473600.0
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as handle:
            text = handle.read()
        after = text.rsplit(")", 1)[1]
        parts = after.split()
        ticks = int(parts[19])
        return ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None
    except Exception:
        return None


def pid_matches(pid, ctime) -> bool:
    if not pid_alive(pid):
        return False
    if ctime is None:
        return True
    now = process_start_time(pid)
    if now is None:
        return True
    return abs(now - ctime) <= 1.0


def _write_pid_file(jobs_dir: Path, job_id: str, pid: int) -> None:
    ctime = process_start_time(pid)
    if ctime is None:
        content = "%d\n" % pid
    else:
        content = "%d\n%r\n" % (pid, ctime)
    pid_path = jobs_dir / (job_id + ".pid")
    tmp_path = jobs_dir / (job_id + ".pid.tmp.%d" % os.getpid())
    tmp_path.write_text(content, encoding="utf-8")
    for attempt in range(21):
        try:
            os.replace(str(tmp_path), str(pid_path))
            return
        except OSError:
            if attempt >= 20:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
                if pid_path.exists():
                    return
                raise
            time.sleep(0.05)


def _read_pid_file(path: Path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return (False, None, None)
    lines = text.splitlines()
    if not lines:
        return (True, None, None)
    try:
        pid = int(lines[0].strip())
    except ValueError:
        return (True, None, None)
    if len(lines) < 2 or not lines[1].strip():
        return (True, pid, None)
    try:
        ctime = float(lines[1].strip())
    except ValueError:
        return (True, pid, None)
    return (True, pid, ctime)


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        except AttributeError:
            return False
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            if not ok:
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False
        return True


def _kept_end(jobs_dir: Path, job_id: str) -> JobState | None:
    """Return the end of a host job as this machine once read it, or None."""
    rc = _read_int_file(jobs_dir / (job_id + ".hostrc"))[1]
    return None if rc is None else JobState("DONE", rc, "")


def _keep_end(jobs_dir: Path, job_id: str, current: JobState) -> None:
    """Keep the exit code of a host job that is DONE, so the host is not asked again."""
    if current.name == "DONE":
        try:
            (jobs_dir / (job_id + ".hostrc")).write_text("%d\n" % current.rc, encoding="utf-8")
        except OSError:
            pass


def state(root, job_id: str) -> JobState:
    jobs_dir = _jobs_dir(root)
    if not (jobs_dir / (job_id + ".json")).exists():
        raise JobError("unknown job: %s" % job_id)
    data = _read_json(jobs_dir, job_id)
    if data.get("host") is not None:
        runner = _host_runner(data)
        present, pid = _read_int_file(jobs_dir / (job_id + ".pid"))
        if not present or pid is None:
            return JobState("DIED", None, "no pid")
        current = _kept_end(jobs_dir, job_id)
        if current is None:
            current = runner.state(data.get("host"), job_id, pid, host_dir=data.get("host_dir"))
            _keep_end(jobs_dir, job_id, current)
        return current
    if (jobs_dir / (job_id + ".done")).exists():
        present, value = _read_int_file(jobs_dir / (job_id + ".rc"))
        if present and value is not None:
            return JobState("DONE", value, "")
        return JobState("DIED", None, "bad rc file")
    if not (jobs_dir / (job_id + ".pid")).exists():
        data = _read_json(jobs_dir, job_id)
        try:
            started = float(data.get("started", 0.0))
        except (TypeError, ValueError):
            started = 0.0
        if time.time() - started < _STARTING_WINDOW_S:
            return JobState("RUNNING", None, "starting")
        return JobState("DIED", None, "never started")
    present, pid, ctime = _read_pid_file(jobs_dir / (job_id + ".pid"))
    if not present or pid is None:
        return JobState("DIED", None, "no process")
    if pid_matches(pid, ctime):
        return JobState("RUNNING", None, "")
    if (jobs_dir / (job_id + ".done")).exists():
        present, value = _read_int_file(jobs_dir / (job_id + ".rc"))
        if present and value is not None:
            return JobState("DONE", value, "")
        return JobState("DIED", None, "bad rc file")
    if (jobs_dir / (job_id + ".stopped")).exists():
        return JobState("DIED", None, "stopped by pl")
    if pid_alive(pid):
        return JobState("DIED", None, "pid reused")
    return JobState("DIED", None, "no process")


def states(root, ids):
    """Yield (host, {job id: JobState}): first what is known here (host None), then one pair per host.

    Each host gets HOST_ASK_S seconds. The jobs it gave no state for are UNKNOWN, with the reason as detail.
    """
    jobs_dir = _jobs_dir(root)
    known, asks = {}, {}
    for job_id in ids:
        data = _read_json(jobs_dir, job_id)
        host = data.get("host")
        present, pid = _read_int_file(jobs_dir / (job_id + ".pid"))
        if host is None or pid is None or _kept_end(jobs_dir, job_id) is not None:
            try:
                known[job_id] = state(root, job_id)
            except JobError as exc:
                known[job_id] = JobState("UNKNOWN", None, str(exc))
        else:
            place = (_host_runner(data), data.get("host_dir"))
            asks.setdefault(host, {}).setdefault(place, []).append((job_id, pid))
    yield None, known
    for host, places in asks.items():
        yield host, _ask_host(jobs_dir, host, places)


def _ask_host(jobs_dir: Path, host, places) -> dict:
    """Return {job id: JobState} for the jobs of one host, with one call per jobs folder there."""
    end = time.monotonic() + HOST_ASK_S
    found, problem = {}, ""
    for (runner, host_dir), pairs in places.items():
        answer = {}
        if not problem:
            try:
                answer = runner.states(host, pairs, host_dir=host_dir, limit_s=max(end - time.monotonic(), 1))
            except JobError as exc:
                problem = str(exc)
        for job_id, _pid in pairs:
            found[job_id] = answer.get(job_id) or JobState("UNKNOWN", None, problem)
            _keep_end(jobs_dir, job_id, found[job_id])
    return found


def listing(root):
    """Yield (host, rows, problem) for each pair of `states`; a row is (id, name, rc, started, cwd)."""
    jobs_dir = _jobs_dir(root)
    ids = sorted(p.stem for p in jobs_dir.glob("*.json") if p.is_file())
    for host, found in states(root, ids):
        rows, problem = [], ""
        for job_id in sorted(found):
            current = found[job_id]
            if current.name == "UNKNOWN":
                problem = current.detail
            data = _read_json(jobs_dir, job_id)
            try:
                started = float(data.get("started", 0.0))
            except (TypeError, ValueError):
                started = 0.0
            cwd = data.get("cwd")
            if not isinstance(cwd, str):
                cwd = ""
            rows.append((job_id, current.name, current.rc, started, cwd))
        yield host, rows, problem


def _write_stop_marker(jobs_dir: Path, job_id: str) -> None:
    try:
        (jobs_dir / (job_id + ".stopped")).write_text(
            "%f\n" % time.time(), encoding="utf-8"
        )
    except OSError:
        pass


def _clear_stop_marker(jobs_dir: Path, job_id: str) -> None:
    try:
        (jobs_dir / (job_id + ".stopped")).unlink()
    except (FileNotFoundError, OSError):
        pass


def stop(root, job_id: str) -> bool:
    current = state(root, job_id)
    if current.name != "RUNNING":
        return False
    jobs_dir = _jobs_dir(root)
    data = _read_json(jobs_dir, job_id)
    if data.get("host") is not None:
        runner = _host_runner(data)
        pid_path = jobs_dir / (job_id + ".pid")
        if not pid_path.exists():
            return False
        _, pid = _read_int_file(pid_path)
        if pid is None:
            return False
        _write_stop_marker(jobs_dir, job_id)
        try:
            ok = runner.stop(data.get("host"), job_id, pid, host_dir=data.get("host_dir"))
        except Exception:
            _clear_stop_marker(jobs_dir, job_id)
            raise
        if not ok:
            _clear_stop_marker(jobs_dir, job_id)
        return ok
    pid_path = jobs_dir / (job_id + ".pid")
    if not pid_path.exists():
        return False
    _, pid, ctime = _read_pid_file(pid_path)
    if pid is None:
        return False
    if not pid_matches(pid, ctime):
        return False
    _write_stop_marker(jobs_dir, job_id)
    if os.name == "nt":
        whole = winjob.open_job(pid)
        if whole is not None:
            winjob.end(whole, pid)
        else:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                )
            except OSError:
                pass
    else:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError:
            _clear_stop_marker(jobs_dir, job_id)
            raise JobError(
                "could not stop job %s: pid %d still running" % (job_id, pid)
            )
    deadline = time.monotonic() + 5.0
    while True:
        if os.name != "nt":
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
        if not pid_matches(pid, ctime):
            if os.name != "nt":
                _end_group(pid)
            return True
        if time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    _clear_stop_marker(jobs_dir, job_id)
    raise JobError(
        "could not stop job %s: pid %d still running" % (job_id, pid)
    )


_WIN_PROC_CMD = "Get-CimInstance Win32_Process | ForEach-Object { if ($_.CreationDate) { '{0} {1} {2}' -f $_.ProcessId, $_.ParentProcessId, ([DateTimeOffset]$_.CreationDate).ToUnixTimeSeconds() } }"


def _descendants(table, root_pid, since) -> list[int]:
    children: dict = {}
    starts: dict = {}
    for pid, ppid, start in table:
        children.setdefault(ppid, []).append(pid)
        try:
            value = float(start)
        except (TypeError, ValueError):
            continue
        if pid not in starts:
            starts[pid] = value
    cutoff = float(since) - 2.0
    ordered: list = []
    seen = {root_pid}
    stack = [root_pid]
    while stack:
        current = stack.pop()
        for pid in children.get(current, ()):
            if pid in seen:
                continue
            seen.add(pid)
            if starts.get(pid) is None or starts[pid] < cutoff:
                continue
            stack.append(pid)
            ordered.append(pid)
    return sorted(ordered)


def _win_proc_table() -> list:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WIN_PROC_CMD],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return []
    rows = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            rows.append((int(parts[0]), int(parts[1]), float(parts[2])))
        except ValueError:
            continue
    return rows


def _end_group(pid) -> None:
    """Wait up to 2 seconds for the process group *pid* to be empty, then kill what is left of it."""
    deadline = time.time() + 2.0
    while True:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return
        except OSError:
            pass
        if time.time() >= deadline:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            return
        time.sleep(0.1)


def kill_leftovers(root, job_id) -> bool:
    try:
        jobs_dir = _jobs_dir(root)
        data = _read_json(jobs_dir, job_id)
        if data.get("host") is not None:
            return False
        present, pid, ctime = _read_pid_file(jobs_dir / (job_id + ".pid"))
        if not present or pid is None:
            return False
        if os.name != "nt":
            try:
                os.waitpid(pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
        if not (jobs_dir / (job_id + ".done")).exists():
            return False
        if os.name != "nt":
            try:
                os.killpg(pid, 0)
            except (ProcessLookupError, PermissionError):
                return False
            os.killpg(pid, signal.SIGTERM)
            _end_group(pid)
            return True
        table = _win_proc_table()
        kids = _descendants(table, pid, ctime or 0.0)
        for child in kids:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(child)],
                    capture_output=True,
                )
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        return bool(kids)
    except (OSError, ValueError, subprocess.SubprocessError, JobError):
        return False


def _read_out(jobs_dir: Path, job_id: str):
    path = jobs_dir / (job_id + ".out")
    try:
        data = path.read_bytes()
    except OSError:
        return ("", 0)
    return (data.decode("utf-8", errors="replace"), len(data))


def output(root, job_id: str) -> str:
    jobs_dir = _jobs_dir(root)
    data = _read_json(jobs_dir, job_id)
    if data.get("host") is not None:
        _host_runner(data).fetch_out(data.get("host"), job_id, jobs_dir / (job_id + ".out"), host_dir=data.get("host_dir"))
    return _read_out(jobs_dir, job_id)[0]


def _started_at(jobs_dir: Path, job_id: str) -> float | None:
    path = jobs_dir / (job_id + ".json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    started = data.get("started", None)
    if isinstance(started, bool):
        return None
    try:
        value = float(started)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    try:
        return path.stat().st_mtime
    except OSError:
        return value


def _report_present(root_path: Path, report, started: float | None) -> bool:
    if started is None:
        return False
    path = root_path / str(report)
    try:
        st = path.stat()
    except OSError:
        st = None
    if st is not None:
        try:
            is_file = path.is_file()
        except OSError:
            return False
        if is_file:
            return st.st_mtime >= started - 2.0
    if not any(char in str(report) for char in "*?["):
        return False
    if Path(str(report)).is_absolute():
        try:
            names = sorted(glob.glob(str(report), recursive=True))
        except (ValueError, NotImplementedError, OSError):
            return False
        for name in names:
            match = Path(name)
            try:
                if not match.is_file():
                    continue
                mtime = match.stat().st_mtime
            except OSError:
                continue
            if mtime >= started - 2.0:
                return True
        return False
    try:
        matches = sorted(root_path.glob(str(report)), key=str)
    except (ValueError, NotImplementedError):
        return False
    for match in matches:
        try:
            if not match.is_file():
                continue
            mtime = match.stat().st_mtime
        except OSError:
            continue
        if mtime >= started - 2.0:
            return True
    return False


def _signature(root_path: Path, out_size: int, report, activity):
    parts: list = [out_size]
    globs: list = []
    if report:
        globs.append(str(report))
    globs.extend(activity or ())
    for pattern in globs:
        if not pattern:
            continue
        if Path(pattern).is_absolute():
            path = Path(pattern)
            try:
                literal = path.is_file()
            except OSError:
                continue
            if literal:
                try:
                    st = path.stat()
                except OSError:
                    continue
                try:
                    rel = str(path.relative_to(root_path))
                except ValueError:
                    rel = str(path)
                parts.append((rel, st.st_size, st.st_mtime))
                continue
            if not any(char in pattern for char in "*?["):
                continue
            try:
                expanded = sorted(glob.glob(pattern, recursive=True))
            except (ValueError, NotImplementedError, OSError):
                continue
            for name in expanded:
                match = Path(name)
                try:
                    if not match.is_file():
                        continue
                    st = match.stat()
                except OSError:
                    continue
                try:
                    rel = str(match.relative_to(root_path))
                except ValueError:
                    rel = str(match)
                parts.append((rel, st.st_size, st.st_mtime))
            continue
        try:
            matches = sorted(root_path.glob(pattern), key=str)
        except (ValueError, NotImplementedError):
            continue
        for match in matches:
            try:
                if not match.is_file():
                    continue
                st = match.stat()
            except OSError:
                continue
            try:
                rel = str(match.relative_to(root_path))
            except ValueError:
                rel = str(match)
            parts.append((rel, st.st_size, st.st_mtime))
    return (parts[0], tuple(parts[1:]))


def _inner_jobs(jobs_dir: Path, job_id: str) -> dict:
    """{id: record} of the jobs that job_id started, and of those that they started."""
    family = {job_id}
    found = {}
    for path in sorted(jobs_dir.glob("*.json")):
        # an id starts with its start time, so an older job is not read
        if path.stem[:_STAMP_LEN] < job_id[:_STAMP_LEN]:
            continue
        data = _read_json(jobs_dir, path.stem)
        parent = data.get("parent")
        if isinstance(parent, str) and parent in family:
            family.add(path.stem)
            found[path.stem] = data
    return found


def _tree_of(folder) -> str | None:
    """The top folder of the git worktree that folder is in, or None."""
    path = Path(os.path.realpath(str(folder)))
    return next((os.path.normcase(str(p)) for p in (path, *path.parents) if (p / ".git").exists()), None)


def _changed_files(tree: str) -> list:
    """(path, size, time) of each file that git calls changed or new in a worktree; [] when git cannot tell."""
    extra: dict = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", tree, "status", "--porcelain", "-z",
             "--no-renames", "--untracked-files=all", "--ignore-submodules"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
            **extra,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    found = []
    for item in filter(None, proc.stdout.decode("utf-8", errors="replace").split("\0")):
        path = os.path.join(tree, item[3:])
        try:
            info = os.stat(path)
        except (OSError, ValueError):
            continue
        found.append((path, info.st_size, info.st_mtime))
    return found


def inner_activity(root, job_id: str) -> list:
    """(name, size, time) of each log of the jobs that job_id started and of each file they or job_id changed (BL-198).

    An implementer writes to its log only at its start and its end, so its files are what shows that it works.
    """
    jobs_dir = _jobs_dir(root)
    parts: list = []
    # others work in the project folder too, so a change there says nothing about this job
    seen = {None, _tree_of(root)}
    family = {job_id: _read_json(jobs_dir, job_id), **_inner_jobs(jobs_dir, job_id)}
    for name, data in family.items():
        if name != job_id:
            try:
                info = (jobs_dir / (name + ".out")).stat()
                parts.append((name, info.st_size, info.st_mtime))
            except OSError:
                parts.append((name, 0, 0.0))
        cwd = data.get("cwd")
        if data.get("host") is None and isinstance(cwd, str):
            tree = _tree_of(cwd)
            if tree not in seen:
                seen.add(tree)
                parts.extend(_changed_files(tree))
    return parts


def _now_hhmm() -> str:
    return time.strftime("%H:%M", time.localtime())


def watch(
    root,
    job_id: str,
    *,
    poll_s=60.0,
    silent_min=12.0,
    report=None,
    activity=(),
    approval=None,
    fail_regex=FAIL_REGEX,
    alive_every=10,
    sleep=time.sleep,
    clock=time.monotonic,
):
    finite = math.isfinite(silent_min)
    window = None
    if finite:
        window = max(1, round(silent_min * 60 / poll_s))
    jobs_dir = _jobs_dir(root)
    if _rc_only(job_id):
        fail_regex = None
    _watch_data = _read_json(jobs_dir, job_id)
    host_alias = _watch_data.get("host")
    host_dir = _watch_data.get("host_dir")
    if host_alias is not None:
        _remote_win = _host_runner(_watch_data)
    root_path = Path(os.path.abspath(str(root)))
    prev_sig = None
    streak = 0
    poll = 0
    lost = None
    while True:
        poll += 1
        if host_alias is not None:
            try:
                current = state(root, job_id)
                _remote_win.fetch_out(host_alias, job_id, jobs_dir / (job_id + ".out"), host_dir=host_dir)
            except JobError as exc:
                now = clock()
                if lost is None:
                    lost = now
                if now - lost >= HOST_LOST_S:
                    yield Event(
                        "LOST",
                        "LOST %s host %s gave no answer for %d min: %s; job %s may still run there, ask again with: pl wait %s"
                        % (_now_hhmm(), host_alias, (now - lost) // 60, exc, job_id, job_id),
                    )
                    return
                sleep(poll_s)
                continue
            lost = None
        if host_alias is None:
            current = state(root, job_id)
        text, size = _read_out(jobs_dir, job_id)
        if current.name in ("DONE", "DIED") and (
            jobs_dir / (job_id + ".stopped")
        ).exists():
            yield Event("STOPPED", "STOPPED %s by pl job stop" % _now_hhmm())
            return
        failed_detail = None
        if fail_regex is not None and not (current.name == "DONE" and current.rc != 0):
            if current.name == "DONE" and current.rc == 0:
                _tail = [line for line in text.splitlines() if line.strip()][-TAIL_LINES:]
                for raw_line in _tail:
                    stripped = raw_line.strip()
                    if stripped.startswith("{") and stripped.endswith("}"):
                        continue
                    m = fail_regex.search(raw_line)
                    if m:
                        failed_detail = "matched '%s': %s" % (m.group(0), stripped[:200])
                        break
            else:
                for raw_line in text.splitlines():
                    m = fail_regex.search(raw_line)
                    if m:
                        failed_detail = "matched '%s': %s" % (m.group(0), raw_line.strip()[:200])
                        break
        if failed_detail is not None:
            yield Event("FAILED", "FAILED %s %s" % (_now_hhmm(), failed_detail))
            return
        if approval is not None and current.name == "RUNNING":
            try:
                approved = approval()
            except Exception:
                approved = False
            if approved:
                yield Event(
                    "APPROVAL", "APPROVAL %s waits on a prompt" % _now_hhmm()
                )
                return
        if current.name == "DONE":
            if report is not None:
                started = _started_at(jobs_dir, job_id)
                if not _report_present(root_path, report, started):
                    detail = "ended without %s" % report
                    yield Event("DIED", "DIED %s %s" % (_now_hhmm(), detail))
                    return
            if current.rc == 0:
                expect = _watch_data.get("expect")
                if isinstance(expect, list):
                    started = _started_at(jobs_dir, job_id)
                    for item in expect:
                        if not _report_present(root_path, item, started):
                            yield Event("FAILED", "FAILED %s missing output: %s" % (_now_hhmm(), item))
                            return
                detail = "rc=%s" % current.rc
                yield Event("DONE", "DONE %s %s" % (_now_hhmm(), detail))
            else:
                detail = "rc=%s" % current.rc
                yield Event("FAILED", "FAILED %s %s" % (_now_hhmm(), detail))
            return
        if current.name == "DIED":
            if report is not None:
                started = _started_at(jobs_dir, job_id)
                if (
                    _report_present(root_path, report, started)
                    and current.detail != "bad rc file"
                ):
                    yield Event("DONE", "DONE %s (no process)" % _now_hhmm())
                    return
            yield Event("DIED", "DIED %s %s" % (_now_hhmm(), current.detail))
            return
        inner = inner_activity(root, job_id) if finite else []
        sig = (_signature(root_path, size, report, activity or ()), inner)
        if prev_sig is not None:
            if sig == prev_sig:
                streak += 1
            else:
                streak = 0
        if finite and window is not None and prev_sig is not None and streak >= window:
            detail = "nothing changed for %s min" % silent_min
            if inner:
                detail += " in its log and its files, those of the jobs it started included"
            yield Event("SILENT", "SILENT %s %s" % (_now_hhmm(), detail))
            return
        prev_sig = sig
        if (poll - 1) % alive_every == 0:
            yield Event("ALIVE", "ALIVE %s out=%dB" % (_now_hhmm(), size))
        sleep(poll_s)
