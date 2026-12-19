"""Machine probes for pl waitfor --probe: free memory, free disk, a reachable host (BL-148g1)."""

from __future__ import annotations

import ctypes
import os
import shutil
import socket
import sys


class ProbeError(ValueError):
    """A probe spec that cannot be parsed or run here."""


def parse(spec):
    """Parse a probe spec into a dict; raise ProbeError on bad input."""
    if ":" not in spec:
        raise ProbeError(
            "bad probe %r: use memory:MB, disk:MB[:PATH] or network:HOST:PORT" % spec
        )
    kind, rest = spec.split(":", 1)
    lowered = kind.lower()
    if lowered == "memory":
        try:
            mb = int(rest)
        except ValueError:
            raise ProbeError(
                "bad probe %r: MB must be a whole number > 0" % spec
            )
        if mb <= 0:
            raise ProbeError(
                "bad probe %r: MB must be a whole number > 0" % spec
            )
        return {"kind": "memory", "mb": mb}
    if lowered == "disk":
        mb_text, _, path = rest.partition(":")
        try:
            mb = int(mb_text)
        except ValueError:
            raise ProbeError(
                "bad probe %r: MB must be a whole number > 0" % spec
            )
        if mb <= 0:
            raise ProbeError(
                "bad probe %r: MB must be a whole number > 0" % spec
            )
        if not path:
            path = "."
        return {"kind": "disk", "mb": mb, "path": path}
    if lowered == "network":
        host, sep, port_text = rest.rpartition(":")
        if not sep or not host:
            raise ProbeError(
                "bad probe %r: use network:HOST:PORT" % spec
            )
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]
        try:
            port = int(port_text)
        except ValueError:
            raise ProbeError(
                "bad probe %r: PORT must be 1-65535" % spec
            )
        if port < 1 or port > 65535:
            raise ProbeError(
                "bad probe %r: PORT must be 1-65535" % spec
            )
        return {"kind": "network", "host": host, "port": port}
    raise ProbeError(
        "unknown probe kind %r: use memory, disk or network" % kind
    )


def available_mb():
    """Return the free physical memory in whole MB."""
    if os.name == "nt":
        class _MemStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        status = _MemStatus()
        status.dwLength = ctypes.sizeof(_MemStatus)
        ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        if not ok:
            raise ProbeError("cannot read the free memory")
        return status.ullAvailPhys // 1048576
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/meminfo", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("MemAvailable:"):
                        parts = line.split()
                        return int(parts[1]) // 1024
        except (OSError, ValueError, IndexError):
            raise ProbeError("cannot read the free memory")
        raise ProbeError("cannot read the free memory")
    raise ProbeError("the memory probe needs Windows or Linux")


def check(probe, avail=None, usage=None, connect=None):
    """Run one probe check; return (ok, detail)."""
    if avail is None:
        avail = available_mb
    if usage is None:
        usage = shutil.disk_usage
    if connect is None:
        connect = socket.create_connection
    kind = probe["kind"]
    if kind == "memory":
        free = avail()
        ok = free >= probe["mb"]
        return (ok, "%d MB free, need %d" % (free, probe["mb"]))
    if kind == "disk":
        path = probe["path"]
        try:
            free = usage(path).free // 1048576
        except OSError as exc:
            return (False, "cannot read free disk at %s: %s" % (path, exc.strerror or exc))
        ok = free >= probe["mb"]
        return (ok, "%d MB free at %s, need %d" % (free, path, probe["mb"]))
    host = probe["host"]
    port = probe["port"]
    try:
        conn = connect((host, port), timeout=5)
        conn.close()
    except OSError as exc:
        return (False, "cannot reach %s:%d: %s" % (host, port, exc.strerror or exc))
    return (True, "connected to %s:%d" % (host, port))
