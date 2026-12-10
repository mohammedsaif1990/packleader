"""Filesystem locks for heavy gates and implementers (B2)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from . import jobs


class LockBusy(RuntimeError):
    pass


HEAVY_GATE = "heavy-gate"


class Lock:
    def __init__(self, name: str, pid: int, path: Path) -> None:
        self.name = name
        self.pid = pid
        self.path = path

    def release(self) -> None:
        try:
            data = Path(self.path).read_bytes()
        except OSError:
            return
        try:
            payload = json.loads(data.decode("utf-8"))
            current = payload.get("pid")
        except (ValueError, AttributeError):
            return
        if current != self.pid:
            return
        try:
            os.unlink(str(self.path))
        except OSError:
            pass

    def __enter__(self) -> "Lock":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def _lock_dir() -> Path:
    override = os.environ.get("PACKLEADER_LOCK_DIR")
    if override:
        path = Path(override)
    else:
        path = Path.home() / ".packleader" / "locks"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_entry(path: Path):
    try:
        raw = path.read_bytes()
    except OSError:
        return ("missing", None, None)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ("raw", None, None)
    pid = payload.get("pid") if isinstance(payload, dict) else None
    if isinstance(pid, bool) or not isinstance(pid, int):
        return ("raw", None, None)
    raw_ctime = payload.get("ctime") if isinstance(payload, dict) else None
    if isinstance(raw_ctime, bool) or not isinstance(raw_ctime, (int, float)):
        return ("pid", pid, None)
    return ("pid", pid, raw_ctime)


def _write_entry(path: Path, pid: int) -> None:
    fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(
            fd,
            json.dumps(
                {
                    "pid": pid,
                    "ctime": jobs.process_start_time(pid),
                    "started": time.time(),
                }
            ).encode("utf-8"),
        )
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(str(path))
        except OSError:
            pass
        raise
    os.close(fd)


def acquire(name: str, pid=None) -> Lock:
    if pid is None:
        pid = os.getpid()
    directory = _lock_dir()
    path = directory / (name + ".lock")
    try:
        _write_entry(path, pid)
        return Lock(name, pid, path)
    except FileExistsError:
        pass
    kind, found, ctime = _read_entry(path)
    if kind == "pid" and jobs.pid_matches(found, ctime):
        raise LockBusy("%s held by pid %d" % (name, found))
    if kind == "raw":
        try:
            mtime = path.stat().st_mtime
        except OSError:
            try:
                _write_entry(path, pid)
            except FileExistsError:
                raise LockBusy("%s held" % name)
            return Lock(name, pid, path)
        if time.time() - mtime < 2:
            raise LockBusy("%s held" % name)
    if kind == "missing":
        try:
            _write_entry(path, pid)
        except FileExistsError:
            raise LockBusy("%s held" % name)
        return Lock(name, pid, path)
    take = directory / (name + ".lock.take")
    try:
        fd = os.open(str(take), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            take_mtime = take.stat().st_mtime
        except OSError:
            try:
                fd = os.open(str(take), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                raise LockBusy("%s held" % name)
            os.close(fd)
        else:
            if time.time() - take_mtime < 10:
                raise LockBusy("%s held" % name)
            try:
                os.unlink(str(take))
            except OSError:
                pass
            try:
                fd = os.open(str(take), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                raise LockBusy("%s held" % name)
            os.close(fd)
    else:
        os.close(fd)
    try:
        kind2, found2, ctime2 = _read_entry(path)
        if kind2 == "pid" and jobs.pid_matches(found2, ctime2):
            raise LockBusy("%s held by pid %d" % (name, found2))
        if kind2 == "raw":
            try:
                mtime2 = path.stat().st_mtime
            except OSError:
                try:
                    _write_entry(path, pid)
                except FileExistsError:
                    raise LockBusy("%s held" % name)
                return Lock(name, pid, path)
            if time.time() - mtime2 < 2:
                raise LockBusy("%s held" % name)
        if kind2 == "missing":
            try:
                _write_entry(path, pid)
            except FileExistsError:
                raise LockBusy("%s held" % name)
            return Lock(name, pid, path)
        try:
            os.unlink(str(path))
        except OSError:
            pass
        try:
            _write_entry(path, pid)
        except FileExistsError:
            raise LockBusy("%s held" % name)
        return Lock(name, pid, path)
    finally:
        try:
            os.unlink(str(take))
        except OSError:
            pass


def worktree_key(path) -> str:
    return hashlib.sha1(
        str(Path(path).resolve()).encode("utf-8")
    ).hexdigest()[:12]


def _held_by_live(name: str) -> bool:
    directory = _lock_dir()
    path = directory / (name + ".lock")
    kind, found, ctime = _read_entry(path)
    if kind == "pid":
        return bool(jobs.pid_matches(found, ctime))
    if kind == "raw":
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        return (time.time() - mtime) < 2
    return False


def implementer_lock(worktree, pid=None) -> Lock:
    key = worktree_key(worktree)
    if _held_by_live("gate-%s" % key):
        raise LockBusy("gate running in this worktree")
    own = acquire("implementer-%s" % key, pid)
    if _held_by_live("gate-%s" % key):
        own.release()
        raise LockBusy("gate running in this worktree")
    return own


def gate_lock(worktree, pid=None) -> Lock:
    key = worktree_key(worktree)
    if _held_by_live("implementer-%s" % key):
        raise LockBusy("implementer running in this worktree")
    own = acquire("gate-%s" % key, pid)
    if _held_by_live("implementer-%s" % key):
        own.release()
        raise LockBusy("implementer running in this worktree")
    return own
