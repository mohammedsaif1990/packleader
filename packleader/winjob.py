"""A named Windows job object per `pl` job, so that a stop ends every process the job started (BL-181a).

`taskkill /T` follows the parent links, and those break when a process in between
has ended, as a Git Bash `exec` or fork does. Windows itself keeps the list of a job object.
"""

from __future__ import annotations

import ctypes
import time

_QUERY = 0x0004
_PROCESS_ID_LIST = 3
_MOST = 4096
_PROCESS_ACCESS = 0x0001 | 0x1000


class _Members(ctypes.Structure):
    _fields_ = [
        ("assigned", ctypes.c_uint32),
        ("count", ctypes.c_uint32),
        ("pids", ctypes.c_size_t * _MOST),
    ]


def _kernel32():
    lib = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    handle, flag, number, text = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_wchar_p
    for name, result, arguments in (
        ("CreateJobObjectW", handle, [handle, text]),
        ("OpenJobObjectW", handle, [number, flag, text]),
        ("QueryInformationJobObject", flag, [handle, ctypes.c_int, handle, number, handle]),
        ("AssignProcessToJobObject", flag, [handle, handle]),
        ("IsProcessInJob", flag, [handle, handle, ctypes.POINTER(flag)]),
        ("GetCurrentProcess", handle, []),
        ("OpenProcess", handle, [number, flag, number]),
        ("TerminateProcess", flag, [handle, number]),
        ("CloseHandle", flag, [handle]),
    ):
        function = getattr(lib, name)
        function.restype = result
        function.argtypes = arguments
    return lib


def _name(pid):
    return "Local\\packleader-job-%d" % pid


def enter(pid) -> bool:
    """Put this process, whose id is *pid*, in its own job object; what it starts joins by itself.

    The handle stays open until the process ends, because the name lives as long as the handle.
    Processes may not leave the job object: Git Bash takes its children out when that is allowed.
    """
    try:
        lib = _kernel32()
        job = lib.CreateJobObjectW(None, _name(pid))
        if not job:
            return False
        if lib.AssignProcessToJobObject(job, lib.GetCurrentProcess()):
            return True
        lib.CloseHandle(job)
        return False
    except (AttributeError, OSError):
        return False


def open_job(pid):
    """Return a handle on the job object of the job runner *pid*, or None when there is none."""
    try:
        return _kernel32().OpenJobObjectW(_QUERY, False, _name(pid)) or None
    except (AttributeError, OSError):
        return None


def _members(lib, job) -> set:
    found = _Members()
    lib.QueryInformationJobObject(job, _PROCESS_ID_LIST, ctypes.byref(found), ctypes.sizeof(found), None)
    return set(found.pids[: min(found.count, _MOST)])


def _to_end(lib, job, pid) -> set:
    """Return the processes of *job* without those of another `pl` job that was started inside it."""
    inside = _members(lib, job)
    left = set(inside)
    for other in inside - {pid}:
        nested = lib.OpenJobObjectW(_QUERY, False, _name(other))
        if nested:
            left -= _members(lib, nested)
            lib.CloseHandle(nested)
    return left


def end(job, pid) -> None:
    """End every process that the job runner *pid* started, and close the handle *job*.

    A `pl` job started inside it goes on: it has its own `pl job stop`.
    """
    lib = _kernel32()
    deadline = time.monotonic() + 5.0
    while True:
        left = _to_end(lib, job, pid)
        for each in left:
            process = lib.OpenProcess(_PROCESS_ACCESS, False, each)
            if not process:
                continue
            here = ctypes.c_int(0)
            if lib.IsProcessInJob(process, job, ctypes.byref(here)) and here.value:
                lib.TerminateProcess(process, 1)
            lib.CloseHandle(process)
        if not left or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    lib.CloseHandle(job)
