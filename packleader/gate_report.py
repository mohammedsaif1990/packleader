"""Parse gate output into short (test name, reason) failure pairs (BL-52)."""

from __future__ import annotations

import re

_UNITTEST_HEADER_RE = re.compile(r"^(FAIL|ERROR): (\S+)(?: \((\S+)\))?\s*$")
_UNITTEST_DASH_RE = re.compile(r"^-{5,}\s*$")
_UNITTEST_END_RE = re.compile(r"^(=|-){5,}\s*$")
_PYTEST_RE = re.compile(r"^(FAILED|ERROR) (\S+)(?: - (.*))?\s*$")
_GRADLE_RE = re.compile(r"^(\S.*?) > (\S.*) FAILED\s*$")

_DISK_FULL_RE = re.compile(
    r"no space left on device|not enough space on the disk|disk quota exceeded|\bENOSPC\b", re.IGNORECASE
)

_REASON_LIMIT = 500


def _short(reason: str) -> str:
    """Collapse whitespace and cut to the first 500 characters."""
    return " ".join(reason.split())[:_REASON_LIMIT]


def disk_full(text: str) -> str:
    """The words with which the output says that a disk was full, or "" (BL-273)."""
    found = _DISK_FULL_RE.search(text)
    return found.group(0) if found else ""


def failures(text: str) -> list[tuple[str, str]]:
    """Parse gate output into ``(test name, reason)`` pairs in order.

    Only the unittest, pytest and Gradle formats described in the
    round-1 brief are recognised; every other line is ignored.
    Pairs are deduplicated by name (the first occurrence is kept).
    """
    lines = text.splitlines()
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(name: str, reason: str) -> None:
        if name in seen:
            return
        seen.add(name)
        found.append((name, _short(reason)))

    for index, line in enumerate(lines):
        match = _UNITTEST_HEADER_RE.match(line)
        if match is not None:
            name = match.group(3) or match.group(2)
            reason = ""
            start = None
            for ahead in range(index + 1, len(lines)):
                if _UNITTEST_DASH_RE.match(lines[ahead]):
                    start = ahead + 1
                    break
            if start is not None:
                end = len(lines)
                for stop in range(start, len(lines)):
                    if _UNITTEST_END_RE.match(lines[stop]):
                        end = stop
                        break
                for body in range(end - 1, start - 1, -1):
                    if lines[body].strip():
                        reason = lines[body]
                        break
            _add(name, reason)
            continue
        match = _PYTEST_RE.match(line)
        if match is not None:
            _add(match.group(2), match.group(3) or "")
            continue
        if line.startswith(">"):
            continue
        match = _GRADLE_RE.match(line)
        if match is not None:
            name = "%s > %s" % (match.group(1), match.group(2))
            reason = ""
            for ahead in range(index + 1, len(lines)):
                later = lines[ahead]
                if not later.strip():
                    continue
                if later[:1] in (" ", "\t"):
                    reason = later.strip()
                break
            _add(name, reason)
            continue
    return found


def known_only(found, patterns) -> bool:
    """Return True when every failure name contains a known pattern."""
    if not found or not patterns:
        return False
    return all(
        any(pattern in name for pattern in patterns)
        for name, _reason in found
    )
