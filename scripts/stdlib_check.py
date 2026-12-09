"""Fail when scanned code imports anything beyond the standard library."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path


ALLOWED_TOP = {"packleader"}


def _iter_py_files(roots):
    files = []
    for root in roots:
        path = Path(root)
        if path.is_file() and path.suffix == ".py":
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(p for p in path.rglob("*.py") if p.is_file()))
    return sorted(files)


def _imports(tree):
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            if not node.module:
                continue
            found.append((node.lineno, node.module.split(".")[0]))
    return found


def main(argv=None):
    """Check imports; return the process exit code."""
    parser = argparse.ArgumentParser(
        description="Fail when code imports anything beyond the standard library.",
    )
    parser.add_argument("paths", nargs="*", default=["packleader", "scripts"])
    args = parser.parse_args(argv)
    for root in args.paths:
        if not Path(root).exists():
            print("%s: no such file or directory" % root)
            return 2
    files = _iter_py_files(args.paths)
    bad = 0
    failed = False
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (OSError, SyntaxError, UnicodeError) as exc:
            print("%s: cannot check: %s" % (path, type(exc).__name__))
            failed = True
            continue
        for lineno, top in _imports(tree):
            if top in ALLOWED_TOP or top in sys.stdlib_module_names:
                continue
            print("%s:%d: non-stdlib import %s" % (path, lineno, top))
            bad += 1
    if not files:
        print("stdlib check: no .py files found")
        return 1
    if bad or failed:
        return 1
    print("stdlib check: ok (%d files)" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
