"""Worktree fingerprint as a git tree id (BL-59)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile


# tool output folders that are never part of a round's change.
TOOL_PATHSPEC = ("--", ".", ":(exclude).radarhound")


def add_pathspec(worktree):
    """Return the pathspec for git add -A: TOOL_PATHSPEC, or ("--", ".") when git ignores .radarhound (git add refuses to name an ignored path, even to exclude it)."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", str(worktree), "check-ignore", "-q", "--", ".radarhound"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **extra,
        )
    except OSError:
        return TOOL_PATHSPEC
    if proc.returncode == 0:
        return ("--", ".")
    return TOOL_PATHSPEC


def tree_fingerprint(worktree) -> str | None:
    """Return the git tree id of the worktree's full working state.

    Computed without touching the real index by using a temporary
    ``GIT_INDEX_FILE``. Returns ``None`` when the fingerprint is
    unreadable (not a repo, unborn HEAD, git failure).
    """
    tmp = tempfile.mkdtemp(prefix="pl-fp-")
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = os.path.join(tmp, "index")
    try:
        extra = {}
        if os.name == "nt":
            extra["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            proc = subprocess.run(
                ["git", "-C", str(worktree), "read-tree", "HEAD"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                **extra,
            )
        except OSError:
            return None
        if proc.returncode != 0:
            return None
        try:
            proc = subprocess.run(
                [
                    "git", "-C", str(worktree),
                    "-c", "core.autocrlf=false", "add", "-A",
                    *add_pathspec(worktree),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                **extra,
            )
        except OSError:
            return None
        if proc.returncode != 0:
            return None
        try:
            proc = subprocess.run(
                ["git", "-C", str(worktree), "write-tree"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                **extra,
            )
        except OSError:
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout.decode("utf-8", errors="replace").strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
