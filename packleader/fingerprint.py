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


def _git(worktree, env, *args):
    """Run git; return (output text, "") or (None, message)."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", str(worktree), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            **extra,
        )
    except OSError as exc:
        return (None, str(exc))
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        return (None, err or "git %s exited %d" % (" ".join(args), proc.returncode))
    return (proc.stdout.decode("utf-8", errors="replace").strip(), "")


def stored_tree(worktree):
    """Return (tree id, "") of what a commit would store now, or (None, message).

    `tree_fingerprint` hashes the bytes on disk. This one lets git convert
    line endings as the repository's own settings say (`core.autocrlf`,
    .gitattributes). It works on a copy of the index; the copy keeps the
    file's time, which git needs to notice a file changed right after the
    index was written.
    """
    index, err = _git(worktree, None, "rev-parse", "--git-path", "index")
    if index is None:
        return (None, err)
    tmp = tempfile.mkdtemp(prefix="pl-fp-")
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = os.path.join(tmp, "index")
    try:
        try:
            shutil.copy2(os.path.join(str(worktree), index), env["GIT_INDEX_FILE"])
        except OSError as exc:
            return (None, str(exc))
        added, err = _git(
            worktree, env, "-c", "core.safecrlf=false", "add", "-A",
            *add_pathspec(worktree)
        )
        if added is None:
            return (None, err)
        return _git(worktree, env, "write-tree")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def snapshot(worktree):
    """Return (commit id, "") of a commit that holds the worktree as it is on disk, or (None, message).

    No branch points to the commit, and the worktree and its index stay as they
    are. The same files on the same HEAD give the same id.
    """
    top, err = _git(worktree, None, "rev-parse", "--show-toplevel")
    if top is None:
        return (None, err)
    when, err = _git(top, None, "show", "-s", "--format=%ct", "HEAD")
    if when is None:
        return (None, err)
    tree, err = stored_tree(top)
    if tree is None:
        return (None, err)
    env = dict(os.environ)
    for who in ("AUTHOR", "COMMITTER"):
        env["GIT_%s_NAME" % who] = "packleader"
        env["GIT_%s_EMAIL" % who] = "packleader@localhost"
        env["GIT_%s_DATE" % who] = "@%s +0000" % when
    return _git(top, env, "commit-tree", tree, "-p", "HEAD", "-m", "worktree as on disk")
