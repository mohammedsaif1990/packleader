"""Resolve file:line cites against the indexed roots."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .. import config
from ..product import Product

CITE_RE = re.compile(
    r"(?:([\w./-]+\.(?:dart|kt|kts|java|xml|arb|md|json|py|php|mjs|cjs|js|"
    r"ts|tsx|ps1|sh|yaml|yml|toml|cfg|ini|txt|go|rs|c|h|cc|cpp|hpp|cs|rb|swift|gradle|properties|html|css|scss|sql|proto|tmpl|tpl|vue))`?\s*)?"
    r":(\d+)(?:-(\d+))?((?:,\d+(?:-\d+)?)*)"
)

SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__"}
)

# How the problem of a cite ends whose file no folder has: with a bare name, and with a path.
MISSING_NAME = " not found: cite it with its directory"
MISSING_PATH = " not found: no file with this path in the folders read"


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


def member_dir(root, member):
    """Return (directory, error): the repository whose files the cites of `member` name."""
    loaded = config.load(root)
    if loaded.errors:
        return (None, "; ".join(loaded.errors))
    try:
        product = Product.from_config(loaded.data)
    except ValueError as exc:
        return (None, str(exc))
    if member not in product.members:
        return (None, "unknown member %s" % member)
    entry = product.members[member]
    if entry.judge_path:
        base = entry.judge_path
    elif entry.host != "local":
        return (None, "member %s is on host %s: set members.%s.judge_path to a clone of its repository on this machine" % (member, entry.host, member))
    elif entry.path:
        base = entry.path
    else:
        return (str(root), None)
    candidate = Path(base)
    return (str(candidate if candidate.is_absolute() else Path(root) / candidate), None)


def member_hint(problems, members) -> str:
    if len(members) < 2:
        return ""
    for problem in problems:
        if problem.endswith((MISSING_NAME, MISSING_PATH)):
            return "note: a cite of a file in another member's repository (members: %s) cannot be checked here; name its repository with pl judge run --cite-root <dir> or add it with --cite-member <id>[@<ref>], write the file name without a line number, or check it with pl judge cites --member <id>" % ", ".join(members)
    return ""


def default_root() -> str:
    """The git top-level of the current directory, else "."."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", ".", "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
            **extra
        )
    except (OSError, ValueError):
        return "."
    if proc.returncode != 0:
        return "."
    if proc.stdout is None or not proc.stdout.strip():
        return "."
    return proc.stdout.strip()


def doc_tree(doc_path, roots, problems) -> str | None:
    """The git tree that holds doc_path when a cite failed in it and no root lies in that tree, else None."""
    found = False
    for problem in problems:
        if isinstance(problem, str) and (
            MISSING_NAME in problem
            or MISSING_PATH in problem
            or " beyond end of file (" in problem
            or " is ambiguous: found as " in problem
        ):
            found = True
            break
    if not found:
        return None
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", os.path.dirname(os.path.abspath(doc_path)), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL,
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
    if proc.stdout is None or not proc.stdout.strip():
        return None
    top = os.path.realpath(proc.stdout.strip())
    key = os.path.normcase(top)
    prefix = key if key.endswith(os.sep) else key + os.sep
    for root in roots:
        real = os.path.normcase(os.path.realpath(root))
        if real == key or real.startswith(prefix):
            return None
    return top


def fenced_lines(lines):
    """Return the set of 0-based indexes of the lines inside closed fenced code, the two fence lines included."""
    inside = set()
    i = 0
    while i < len(lines):
        stripped = lines[i].lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            marker = stripped[:3]
            k = None
            for j in range(i + 1, len(lines)):
                if lines[j].lstrip().startswith(marker):
                    k = j
                    break
            if k is not None:
                for n in range(i, k + 1):
                    inside.add(n)
                i = k + 1
                continue
        i += 1
    return inside


def _rev_parse(root, what):
    """The folder that git rev-parse *what* names for root, in one spelling, or None outside git."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", root, "rev-parse", what],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
            **extra
        )
    except (OSError, ValueError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return os.path.normcase(os.path.realpath(os.path.join(root, proc.stdout.strip())))


def repository(root):
    """The git folder that all worktrees of root's repository share, or None outside git."""
    return _rev_parse(root, "--git-common-dir")


def _read_order(roots, disk, own=()):
    """The roots with those of *disk* first that are worktrees of the same repository as another root.

    A folder in the checkout of one of *own*, where a ref is taken from, stays in its place: it can be behind the ref.
    """
    given = [root for root in roots if os.path.abspath(root) in disk]
    if not given:
        return list(roots)
    others = {repository(root) for root in roots if root not in given}
    first = [root for root in given if repository(root) in others - {None}]
    if own and first:
        tops = {_rev_parse(folder, "--show-toplevel") for folder in own} - {None}
        first = [root for root in first if _rev_parse(root, "--show-toplevel") not in tops]
    return first + [root for root in roots if root not in first]


def scan(doc, roots, disk_roots=(), own=()):
    """Check every file:line cite; return (problems, report)."""
    parts = doc.split("\n")
    fenced = fenced_lines(parts)
    for idx in fenced:
        parts[idx] = ""
    doc = "\n".join(parts)
    matches = list(CITE_RE.finditer(doc))
    disk = {os.path.abspath(d) for d in disk_roots}
    tracked_cache = {}
    by_base = {}
    if matches:
        roots = _read_order(roots, disk, own)
        _, by_base = _index(roots)
    problems = []
    report = []
    current = None
    for match in matches:
        file_part = match.group(1)
        bare = file_part is None
        doc_line = doc.count("\n", 0, match.start()) + 1
        # A name right after % or a quote is a piece of quoted code (the tail of
        # a format placeholder, a string): it counts only when such a file is there.
        quoted = not bare and match.start() > 0 and doc[match.start() - 1] in "%\"'"
        previous = current
        if file_part is not None:
            current = file_part
            name = file_part
        else:
            if match.start() > 0 and (doc[match.start() - 1].isalnum() or doc[match.start() - 1] in "_./-\"'"):
                continue
            if current is None:
                continue
            name = current
        first = int(match.group(2))
        last = int(match.group(3)) if match.group(3) is not None else first
        path = None
        untracked = False
        for root in roots:
            cand = os.path.join(root, name)
            if os.path.exists(cand):
                if os.path.isfile(cand) and os.path.abspath(root) not in disk:
                    if root not in tracked_cache:
                        files = _ls_files(root)
                        if files is None:
                            tracked_cache[root] = None
                        elif os.name == "nt":
                            tracked_cache[root] = set(f.lower() for f in files)
                        else:
                            tracked_cache[root] = set(files)
                    tracked = tracked_cache[root]
                    key = os.path.normpath(name).replace(os.sep, "/")
                    if os.name == "nt":
                        key = key.lower()
                    if tracked is not None and key not in tracked:
                        untracked = True
                        continue
                path = cand
                break
        if path is None and untracked:
            problems.append(
                "%s is not tracked by git: pl judge run reads the committed file at --ref; commit it or cite a tracked file" % name
            )
            continue
        if path is None:
            cands = by_base.get(name.split("/")[-1], [])
            uniq = []
            for rel, _ in cands:
                if rel not in uniq:
                    uniq.append(rel)
            if len(uniq) > 1 and "/" in name:
                ending = "/" + os.path.normpath(name).replace(os.sep, "/")
                uniq = [rel for rel in uniq if ("/" + rel).endswith(ending)] or uniq
            if len(uniq) == 1:
                for rel, root in cands:
                    if rel == uniq[0]:
                        path = os.path.join(root, rel)
                        break
        if path is None and quoted:
            current = previous
            continue
        if path is None:
            if len(uniq) > 1:
                shown = ", ".join(uniq[:5])
                if len(uniq) > 5:
                    shown += ", ..."
                problems.append(
                    "%s is ambiguous: found as %s; cite it with its %s"
                    % (name, shown, "full path" if "/" in name else "directory")
                )
            else:
                problems.append(name + (MISSING_PATH if "/" in name else MISSING_NAME))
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
                if bare:
                    problems.append(
                        "line %d: :%d has no file name, so it was read as %s:%d, which is beyond end of file (%d lines); name the file" % (doc_line, lo, name, lo, count)
                    )
                else:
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
