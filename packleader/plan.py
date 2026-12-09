"""Audit folder skeleton for a batch (`pl plan new`)."""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

from . import config
from .product import Product

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
NUMBERED_RE = re.compile(r"^([0-9]+)-")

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
    if not SLUG_RE.match(slug):
        _error("slug must be lowercase letters, digits and dashes (max 40)")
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
    for _num, name in numbered:
        if name.split("-", 1)[1] == slug:
            _error("plan %s exists: %s" % (slug, audit / name))
            return 2
    nn = max([num for num, _name in numbered] + [0]) + 1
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
        BRIEF.replace("{slug}", slug).replace("{member}", member_id)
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
