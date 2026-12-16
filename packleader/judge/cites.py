"""Resolve file:line cites against the indexed roots."""

from __future__ import annotations

import os
import re
import subprocess

CITE_RE = re.compile(
    r"(?:([\w./-]+\.(?:dart|kt|kts|java|xml|arb|md|json|py|php|mjs|cjs|js|"
    r"ts|tsx|ps1|sh|yaml|yml|toml|cfg|ini|txt))`?\s*)?"
    r":(\d+)(?:-(\d+))?((?:,\d+(?:-\d+)?)*)"
)

SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__"}
)


def _ls_files(root):
    """List tracked paths with git, or None when git cannot do it."""
    try:
        extra = {}
        if os.name == "nt":
            extra["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(
            ["git", "-C", root, "ls-files"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
            **extra
        )
    except (OSError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    return [line for line in proc.stdout.splitlines() if line]


def _walk_files(root):
    """List paths under root, skipping tool and cache directories."""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in filenames:
            full = os.path.join(dirpath, name)
            found.append(os.path.relpath(full, root).replace(os.sep, "/"))
    return found


def _index(roots):
    """Return (entries, by_basename) for every root."""
    entries = []
    for root in roots:
        files = _ls_files(root)
        if files is None:
            files = _walk_files(root)
        for rel in files:
            entries.append((rel.replace(os.sep, "/"), root))
    by_base = {}
    for rel, root in entries:
        by_base.setdefault(rel.split("/")[-1], []).append((rel, root))
    return entries, by_base


def scan(doc, roots):
    """Check every file:line cite; return (problems, report)."""
    matches = list(CITE_RE.finditer(doc))
    by_base = {}
    if matches:
        _, by_base = _index(list(roots))
    problems = []
    report = []
    current = None
    for match in matches:
        file_part = match.group(1)
        if file_part is not None:
            current = file_part
            name = file_part
        else:
            if current is None:
                continue
            name = current
        first = int(match.group(2))
        last = int(match.group(3)) if match.group(3) is not None else first
        path = None
        for root in roots:
            cand = os.path.join(root, name)
            if os.path.exists(cand):
                path = cand
                break
        if path is None:
            cands = by_base.get(name.split("/")[-1], [])
            uniq = []
            for rel, _ in cands:
                if rel not in uniq:
                    uniq.append(rel)
            if len(uniq) == 1:
                for rel, root in cands:
                    if rel == uniq[0]:
                        path = os.path.join(root, rel)
                        break
        if path is None:
            problems.append(
                "%s not found or ambiguous: cite it with its directory" % name
            )
            continue
        pairs = [(first, last)]
        tail = match.group(4) or ""
        for item in tail.split(",")[1:]:
            lo, _, hi = item.partition("-")
            pairs.append((int(lo), int(hi) if hi else int(lo)))
        try:
            with open(path, "r", encoding="utf-8") as handle:
                content = handle.read()
        except (OSError, UnicodeError) as exc:
            problems.append("%s: %s" % (name, exc))
            first_head = "--- %s:%d" % (name, first)
            if match.group(3) is not None:
                first_head += "-%d" % last
            report.append(first_head)
            continue
        file_lines = content.splitlines()
        count = len(file_lines)
        for lo, hi in pairs:
            head = "--- %s:%d" % (name, lo)
            if hi != lo:
                head += "-%d" % hi
            if lo < 1 or lo > count:
                problems.append(
                    "%s:%d beyond end of file (%d lines)" % (name, lo, count)
                )
            report.append(head)
            stop = hi if hi < lo + 2 else lo + 2
            for num in range(lo, stop + 1):
                if 1 <= num <= count:
                    report.append(
                        "   %d: %s" % (num, file_lines[num - 1].strip()[:150])
                    )
    return (problems, "\n".join(report))
