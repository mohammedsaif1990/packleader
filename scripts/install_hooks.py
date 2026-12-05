"""Install the privacy pre-commit and commit-msg hooks."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


MARKER = "# packleader privacy hook"


def _build_parser():
    parser = argparse.ArgumentParser(
        description="Install the privacy pre-commit and commit-msg hooks.",
    )
    parser.add_argument("--repo", default=".", help="repository to change")
    return parser


def _hook_text(python, extra):
    lines = [
        "#!/bin/sh",
        MARKER,
        'cd "$(git rev-parse --show-toplevel)"',
        '"%s" scripts/privacy_check.py %s' % (python, extra),
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    """Write both hooks; return the process exit code."""
    args = _build_parser().parse_args(argv)
    proc = subprocess.run(
        ["git", "-C", str(args.repo), "rev-parse", "--git-path", "hooks"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        print(
            "install hooks: not a git repository: %s" % args.repo, file=sys.stderr
        )
        return 2
    hooks_dir = proc.stdout.decode("utf-8", errors="replace").strip()
    hooks_path = Path(hooks_dir)
    if not hooks_path.is_absolute():
        hooks_path = Path(args.repo) / hooks_dir
    hooks_path.mkdir(parents=True, exist_ok=True)
    python = sys.executable.replace("\\", "/")
    wanted = {
        "pre-commit": _hook_text(python, "--staged"),
        "commit-msg": _hook_text(python, '--message "$1"'),
    }
    for name, _text in wanted.items():
        path = hooks_path / name
        if path.exists():
            try:
                current = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                current = ""
            lines = current.splitlines()
            if len(lines) < 2 or lines[1] != MARKER:
                print(
                    "hook exists and is not Packleader's: %s" % path,
                    file=sys.stderr,
                )
                return 1
    for name, text in wanted.items():
        path = hooks_path / name
        path.write_text(text, encoding="utf-8", newline="\n")
        os.chmod(path, 0o755)
    print("installed: pre-commit, commit-msg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
