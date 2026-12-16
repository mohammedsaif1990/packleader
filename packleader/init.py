"""Create a valid product pack in one command (`pl init`)."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import __version__, config


PACK = """\
# Packleader product pack (schema 1). Written by `pl init`; edit freely, then run `pl config check`.
version = {version}
schema = 1
product = {product}

{members}

# Optional sections, shown with example values. Remove the leading "# " to use one.
#
# A member's repo is the project root unless it sets a path (absolute, or relative to the root):
#   path = "../other-repo"
#   remote = "git@example.com:team/other-repo.git"
#   forge = "github"            # github, gitlab or none
#   host = "build-box"          # a host from [hosts]; default local
#
# [roles.judge]
# agent = "claude"
# model = "claude-sonnet-5-5"
# effort = "medium"
#
# [hosts.build-box]
# ssh = "build-box"             # an ssh alias from your ssh config
# os = "windows"
# work_root = "C:/work"         # required for every non-local host
#
# [judge]
# rules = ["docs/judge-rules.md"]   # text files appended to the judge prompt's RULES line

# The agent that `pl implement` starts.
[roles.implementer]
agent = "claude"
# fallback = []
"""


_PRODUCT_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_OUTSIDE_RE = re.compile(r"[^a-z0-9-]+")


def _default_product(root) -> str:
    """Derive the product name from the root directory's base name."""
    base = os.path.basename(os.path.abspath(root))
    slug = _OUTSIDE_RE.sub("-", base.lower()).strip("-")
    return slug or "product"


def _member_error(value) -> str:
    return "--member must be ID:ROLE[:BASE] (got %s)" % value


def run(root, product=None, members=None) -> int:
    """Write ``<root>/.packleader/product.toml``; return the exit code."""
    if product is None:
        product = _default_product(root)
    elif not _PRODUCT_RE.match(product):
        print(
            "packleader: error: --product must match ^[a-z0-9][a-z0-9-]*$",
            file=sys.stderr,
        )
        return 2
    parsed: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    if members is None:
        parsed.append((product, "app", "main"))
    else:
        for value in members:
            parts = value.split(":")
            if len(parts) == 2:
                mid, role, base = parts[0], parts[1], "main"
            elif len(parts) == 3:
                mid, role, base = parts
            else:
                print(
                    "packleader: error: %s" % _member_error(value),
                    file=sys.stderr,
                )
                return 2
            if not _ID_RE.match(mid) or not role.strip() or not base.strip():
                print(
                    "packleader: error: %s" % _member_error(value),
                    file=sys.stderr,
                )
                return 2
            if mid in seen:
                print(
                    "packleader: error: member %s given twice" % mid,
                    file=sys.stderr,
                )
                return 2
            seen.add(mid)
            parsed.append((mid, role, base))
    blocks = [
        "[members.%s]\nrole = %s\nbase = %s\n# gates = { test = \"python -m unittest discover -s tests\" }\n# test_cmd = \"python -m unittest {tests}\""
        % (mid, json.dumps(role), json.dumps(base))
        for mid, role, base in parsed
    ]
    text = (
        PACK.replace("{version}", json.dumps(__version__))
        .replace("{product}", json.dumps(product))
        .replace("{members}", "\n\n".join(blocks))
    )
    path = Path(root) / config.PACK_DIR / config.PACK_FILE
    if path.exists():
        print(
            "packleader: error: %s exists; edit it or remove it first" % path,
            file=sys.stderr,
        )
        return 2
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    loaded = config.load(root)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 1
    print("created %s" % path)
    hint = root
    if any(c.isspace() or c in "&|<>^()';,!%{}[]" for c in str(root)):
        hint = '"%s"' % root
    print("next: pl config check --root %s" % hint)
    return 0
