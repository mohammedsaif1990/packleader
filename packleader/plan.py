"""Audit folder skeleton for a batch (`pl plan new`)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

from . import config
from .judge import history as _history
from .product import Product

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
NUMBERED_RE = re.compile(r"^([0-9]+)-")
AUDIT_PREFIX_RE = re.compile(r"^(?:\./|\.\\)?audit[/\\]+")

PLAN = """\
# Plan {nn}-{slug}

Member: {member}. Started {date}.

## Goal
TBD: one paragraph, in the owner's words where possible.

## Items
1. TBD

## Out of scope
TBD
"""

SOURCE = """\
# Source: {slug}

The owner's own words for this task (verbatim), the backlog rows it implements, and the verified findings it
fixes, each as a numbered item. The judge checks the brief against this file.

1. TBD
"""

TRACKER = """\
# Tracker: {nn}-{slug}

- {date}: plan created for member {member}
"""

BRIEF = """\
# Brief {slug}, member {member}, round 1

Rules: TBD (what the implementer may create and change; never commit, push or install).

## Decisions
- D1 TBD

## Inventory
### Functions changed
TBD (each function: file:line, callers from a grep with the count)
### Siblings
TBD
### Registration
TBD
### Edges
TBD
### Harness
TBD
### State readers
TBD
### Tests pinning today
TBD

## Do
At most {max_items} Do items ([judge] max_items in product.toml); a plan that needs more is split.
1. TBD

## Tests
- T1 TBD (Do 1): asserts `TBD`. Red on base: TBD.
"""


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _warn(msg):
    print("packleader: warning: %s" % msg, file=sys.stderr)


def new(root, slug, member=None, today=None) -> int:
    """Create ``<root>/audit/NN-<slug>/`` with its four files; return the exit code."""
    given = slug
    prefixed = AUDIT_PREFIX_RE.match(slug) is not None
    slug = AUDIT_PREFIX_RE.sub("", slug, count=1).rstrip("/\\")
    if not SLUG_RE.match(slug):
        _error("slug must be lowercase letters, digits and dashes (max 40); give only the name, pl plan new makes audit/NN-<slug> itself")
        return 2
    loaded = config.load(root)
    for warning in loaded.warnings:
        _warn(warning)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    try:
        product = Product.from_config(loaded.data)
    except ValueError as exc:
        _error(exc)
        return 2
    if member is not None:
        if member not in product.members:
            _error("unknown member %s" % member)
            return 2
        member_id = member
    elif len(product.members) == 1:
        member_id = next(iter(product.members))
    else:
        _error(
            "--member is required (members: %s)"
            % ", ".join(product.members)
        )
        return 2
    audit = Path(root) / "audit"
    numbered = []
    if audit.is_dir():
        for child in audit.iterdir():
            if not child.is_dir():
                continue
            hit = NUMBERED_RE.match(child.name)
            if hit:
                numbered.append((int(hit.group(1)), child.name))
    nn = max([num for num, _name in numbered] + [0]) + 1
    hit = NUMBERED_RE.match(slug)
    if hit and (prefixed or int(hit.group(1)) <= nn):
        rest = slug[hit.end():]
        if not SLUG_RE.match(rest):
            _error("slug %s has no name after its number" % given)
            return 2
        print("packleader: note: %s starts with a plan number; using %s (the folder is numbered %02d)" % (given, rest, nn), file=sys.stderr)
        slug = rest
    for _num, name in numbered:
        if name.split("-", 1)[1] == slug:
            _error("plan %s exists: %s" % (slug, audit / name))
            return 2
    nn_text = "%02d" % nn
    if today is None:
        day_text = date.today().isoformat()
    else:
        day_text = today.isoformat()
    folder = audit / ("%s-%s" % (nn_text, slug))
    plan_text = (
        PLAN.replace("{nn}", nn_text)
        .replace("{slug}", slug)
        .replace("{member}", member_id)
        .replace("{date}", day_text)
    )
    source_text = SOURCE.replace("{slug}", slug)
    tracker_text = (
        TRACKER.replace("{nn}", nn_text)
        .replace("{slug}", slug)
        .replace("{member}", member_id)
        .replace("{date}", day_text)
    )
    brief_text = (
        BRIEF.replace("{slug}", slug)
        .replace("{member}", member_id)
        .replace("{max_items}", str(config.judge_max_items(loaded.data)))
    )
    brief_name = "brief_%s_r1.md" % member_id
    files = (
        ("plan.md", plan_text),
        ("source.md", source_text),
        ("tracker.md", tracker_text),
        (brief_name, brief_text),
    )
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files:
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    print("created %s" % folder)
    for name, _text in files:
        print("  %s" % name)
    return 0


def _heading_re(name):
    """Match the heading `## name`, also with a remark in brackets or a colon after it."""
    return re.compile(r"^##\s+%s\s*(?:\([^)]*\)\s*)?:?\s*$" % name, re.IGNORECASE)


_SECTION_HEADING_RE = _heading_re("Sections")
_OWNERSHIP_HEADING_RE = _heading_re("File ownership")
_BLOCK_END_RE = re.compile(r"^##\s")
_SECTION_LINE_RE = re.compile(r"^-\s+(S[0-9]+):\s*(\S.*)$")
_PARENT_LINE_RE = re.compile(r"^Parent:\s*(\S.*?)\s*$")
_COVERS_LINE_RE = re.compile(r"^Covers:\s*(\S.*?)\s*$")
_COVERS_ID_RE = re.compile(r"^S[0-9]+$")
_GOAL_HEADING_RE = _heading_re("Goal")
_CONSTRAINTS_HEADING_RE = _heading_re("Constraints")


def _block_lines(lines, heading_re):
    start = None
    for i, line in enumerate(lines):
        if heading_re.match(line):
            start = i + 1
            break
    if start is None:
        return []
    collected = []
    for line in lines[start:]:
        if _BLOCK_END_RE.match(line):
            break
        collected.append(line)
    return collected


def _block_text(lines):
    cleaned = [line.rstrip() for line in lines]
    while cleaned and not cleaned[0].strip():
        del cleaned[0]
    while cleaned and not cleaned[-1].strip():
        del cleaned[-1]
    return "\n".join(cleaned)


def parent_context(text):
    """Return (goal, constraints) from a parent plan, or None without a goal."""
    lines = text.splitlines()
    goal = _block_text(_block_lines(lines, _GOAL_HEADING_RE))
    if not goal:
        return None
    constraints = _block_text(
        _block_lines(lines, _CONSTRAINTS_HEADING_RE)
    )
    return (goal, constraints)


def _parent_sections(lines):
    ids = []
    for line in _block_lines(lines, _SECTION_HEADING_RE):
        hit = _SECTION_LINE_RE.match(line)
        if hit:
            ids.append(hit.group(1))
    return ids


def _parent_ownership(lines):
    entries = []
    for line in _block_lines(lines, _OWNERSHIP_HEADING_RE):
        hit = _SECTION_LINE_RE.match(line)
        if hit:
            raw = hit.group(2)
            paths = []
            for item in raw.split(","):
                fixed = item.strip().replace("\\", "/")
                if fixed:
                    paths.append(fixed)
            entries.append((hit.group(1), paths))
    return entries


def _child_parent_value(lines):
    for line in lines:
        hit = _PARENT_LINE_RE.match(line)
        if hit:
            return hit.group(1)
    return None


def _child_covers_text(lines):
    for line in lines:
        hit = _COVERS_LINE_RE.match(line)
        if hit:
            return hit.group(1)
    return None


def _split_ids(text):
    return [item for item in re.split(r"[,\s]+", text) if item]


def _resolves(child_path, value, parent):
    try:
        return os.path.samefile(
            Path(child_path).parent / value, parent
        )
    except OSError:
        return False


def split_check(parent, children, root=".") -> int:
    """Check that child plans cover every parent section; return exit code."""
    try:
        parent_bytes = Path(parent).read_bytes()
        parent_text = parent_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _error("cannot read %s: %s" % (parent, type(exc).__name__))
        return 2
    parent_sha = hashlib.sha256(parent_bytes).hexdigest()
    child_texts = []
    for child_path in children:
        try:
            child_texts.append(
                Path(child_path).read_text(encoding="utf-8")
            )
        except (OSError, UnicodeDecodeError) as exc:
            _error(
                "cannot read %s: %s"
                % (child_path, type(exc).__name__)
            )
            return 2
    parent_name = Path(parent).name
    child_names = [Path(item).name for item in children]
    problems = []
    parent_lines = parent_text.splitlines()
    section_ids = _parent_sections(parent_lines)
    distinct_sections = []
    seen_sections = set()
    for sid in section_ids:
        if sid not in seen_sections:
            seen_sections.add(sid)
            distinct_sections.append(sid)
    if not section_ids:
        problems.append('parent: no sections under "## Sections"')
    else:
        seen_once = set()
        for sid in section_ids:
            if sid in seen_once:
                problems.append("parent: duplicate section %s" % sid)
            else:
                seen_once.add(sid)
    ownership_entries = _parent_ownership(parent_lines)
    ownership_table = {}
    ownership_order = []
    for oid, paths in ownership_entries:
        if oid not in ownership_table:
            ownership_table[oid] = []
            ownership_order.append(oid)
        for path in paths:
            if path not in ownership_table[oid]:
                ownership_table[oid].append(path)
    for oid in ownership_order:
        if oid not in seen_sections:
            problems.append(
                "parent: file ownership names unknown section %s" % oid
            )
    section_set = set(distinct_sections)
    covers_sets = []
    for index, child_path in enumerate(children):
        name = child_names[index]
        lines = child_texts[index].splitlines()
        parent_value = _child_parent_value(lines)
        if parent_value is None:
            problems.append("%s: no Parent: line" % name)
        elif not _resolves(child_path, parent_value, parent):
            problems.append(
                "%s: Parent: %s is not %s"
                % (name, parent_value, parent_name)
            )
        covers_text = _child_covers_text(lines)
        if covers_text is None:
            problems.append("%s: no Covers: line" % name)
            covers_sets.append(set())
            continue
        ids = _split_ids(covers_text)
        if not ids:
            problems.append("%s: no Covers: line" % name)
            covers_sets.append(set())
            continue
        valid = set()
        for cid in ids:
            if not _COVERS_ID_RE.match(cid):
                problems.append(
                    "%s: Covers: bad id %s" % (name, cid)
                )
            else:
                valid.add(cid)
                if cid not in section_set:
                    problems.append(
                        "%s: covers unknown section %s" % (name, cid)
                    )
        covers_sets.append(valid)
    for sid in distinct_sections:
        covering = [
            child_names[i]
            for i in range(len(children))
            if sid in covers_sets[i]
        ]
        if not covering:
            problems.append("%s: not covered by any child" % sid)
        elif len(covering) > 1:
            problems.append(
                "%s: covered by %d children (%s)"
                % (sid, len(covering), ", ".join(covering))
            )
    all_paths = set()
    for paths in ownership_table.values():
        all_paths.update(paths)
    for path in sorted(all_paths):
        listing = {
            oid
            for oid, paths in ownership_table.items()
            if path in paths
        }
        owners = []
        seen_owner_paths = set()
        for i in range(len(children)):
            if covers_sets[i] & listing:
                if children[i] not in seen_owner_paths:
                    seen_owner_paths.add(children[i])
                    owners.append(child_names[i])
        if len(owners) >= 2:
            problems.append(
                "file %s: owned by children %s"
                % (path, ", ".join(owners))
            )
    covered = sum(
        1
        for sid in distinct_sections
        if any(sid in valid for valid in covers_sets)
    )
    total = len(distinct_sections)
    percent = (100 * covered // total) if total else 0
    stale = []
    for index, child_path in enumerate(children):
        history_path = _history.history_file(root, child_path)
        try:
            history_text = history_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError):
            problems.append(
                "%s: bad judge history" % child_names[index]
            )
            continue
        try:
            history = json.loads(history_text)
        except ValueError:
            problems.append(
                "%s: bad judge history" % child_names[index]
            )
            continue
        if not isinstance(history, list):
            problems.append(
                "%s: bad judge history" % child_names[index]
            )
            continue
        recorded = None
        for entry in history:
            if not isinstance(entry, dict):
                continue
            value = entry.get("parent_sha256")
            if not isinstance(value, str):
                continue
            recorded = value
        if recorded is None:
            continue
        if recorded != parent_sha:
            stale.append(child_names[index])
    for problem in problems:
        print("- %s" % problem)
    for name in stale:
        print("STALE: %s" % name)
    print("COVERAGE: %d/%d sections (%d%%)" % (covered, total, percent))
    failed = len(problems) + len(stale)
    if failed:
        print("SPLIT: fail %d problems" % failed)
        return 1
    print("SPLIT: ok")
    return 0
