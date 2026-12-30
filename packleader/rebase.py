"""Re-record a round's base after a clean worktree rebase (`pl rebase`, BL-92)."""

from __future__ import annotations

import os
import sys

from . import config
from .pipeline import rounds, state
from .verify import _git_bytes


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _decode(raw):
    return raw.decode("utf-8", errors="replace")


# How a worktree was moved, by the first item that `head_moved` returns.
MOVED = {"newer": "to a newer base", "off": "to a history without its base"}


def head_moved(git, base_sha, head) -> tuple:
    """Say where the commits between a round's base and HEAD come from.

    `git(*args)` returns (output or None, error). The result is ("newer", "") when
    another branch holds them all (the worktree was moved to a newer base),
    ("own", text) when some were made in the worktree, ("off", "") when HEAD does
    not contain the base, and ("", "") when HEAD is the base or git cannot tell.
    The text names those commits and, when no merge is among the new commits, the
    command that takes them back.
    """
    if head == base_sha:
        return ("", "")
    left, _err = git("rev-list", "--count", "%s..%s" % (head, base_sha))
    if not left:
        return ("", "")
    if _decode(left).strip() != "0":
        return ("off", "")
    name, _err = git("rev-parse", "--abbrev-ref", "HEAD")
    if name is None:
        return ("", "")
    branch = _decode(name).strip()
    out, _err = git(
        "log", "--no-merges", "--format=%h %s", "%s..%s" % (base_sha, head),
        "--not", "--exclude=" + branch, "--branches",
        "--exclude=*/" + branch, "--remotes",
    )
    if out is None:
        return ("", "")
    own = [line for line in _decode(out).splitlines() if line.strip()]
    if not own:
        return ("newer", "")
    text = "; ".join(own[:3])
    if len(own) > 3:
        text += " and %d more" % (len(own) - 3)
    merges, _err = git("log", "--merges", "--format=%h", "%s..%s" % (base_sha, head))
    if merges is not None and not _decode(merges).strip():
        text += "; to take them back, run git reset --soft %s~1 there" % own[-1].split()[0]
    return ("own", text)


def command(batch, member, n, onto=None) -> str:
    """The `pl rebase` line for one round."""
    line = 'pl rebase "%s" --member %s --round %s' % (batch, member, n)
    return line if onto is None else "%s --onto %s" % (line, onto[:12])


def run(root, batch_dir, member=None, round_n=None, onto=None) -> int:
    """Re-record the round base after a rebase; return the process exit code.

    `onto` names the new base when HEAD does not contain the old one.
    """
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    batch = str(batch_dir)
    try:
        data = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    try:
        member, n, rnd = rounds.resolve(data, batch, member, round_n)
    except rounds.RoundError as exc:
        _error(exc)
        return 2
    steps = rnd.get("steps")
    if not isinstance(steps, dict):
        steps = {}
    refusal = rounds.implement_refusal(steps, n, member, root)
    if refusal is not None:
        _error(refusal)
        return 2
    host_name = rnd.get("host")
    if host_name:
        from . import remote_git as _rebase_remote_git
        from . import worktree as _wt

        _found_host, _host_code = _wt.host_of(root, member)
        if _host_code != 0:
            return 2
        if _found_host is None:
            _error(
                "round %s of %s was put for host %s, but the member is local"
                % (n, member, host_name)
            )
            return 2
        if _found_host.name != host_name:
            _error(
                "round %s of %s was put for host %s, but the member is on %s"
                % (n, member, host_name, _found_host.name)
            )
            return 2
        worktree = rnd.get("worktree")
        if not isinstance(worktree, str) or not worktree:
            _error(
                "worktree %s for round %s of %s is not set"
                % (worktree, n, member)
            )
            return 2
        host = _found_host
        remote = True
    else:
        host = None
        remote = False
        worktree = rnd.get("worktree")
        if not isinstance(worktree, str) or not os.path.isdir(worktree):
            _error(
                "worktree %s for round %s of %s is not a directory"
                % (worktree, n, member)
            )
            return 2

    def git(*args):
        if remote:
            body, err = _rebase_remote_git.run_git(host, worktree, *args)
            if body is None:
                return (None, err)
            return (body.encode("utf-8"), "")
        return _git_bytes(worktree, *args)

    if "commit" in steps:
        _error("round %s of %s is already committed" % (n, member))
        return 2
    base_sha = rnd.get("base_sha")
    if not isinstance(base_sha, str) or not base_sha:
        _error("round %s of %s has no base commit" % (n, member))
        return 2
    head_out, head_err = git("rev-parse", "HEAD")
    if head_out is None:
        _error("HEAD unreadable: %s" % head_err)
        return 2
    head = _decode(head_out).strip()
    if onto is not None:
        onto_out, onto_err = git("rev-list", "-n", "1", "--end-of-options", onto, "--")
        if onto_out is None:
            _error("--onto %s is not a commit there: %s" % (onto, onto_err))
            return 2
        named = _decode(onto_out).strip()
        if named != head:
            _error(
                "HEAD is %s, not %s (--onto %s); move the worktree there first"
                % (head[:12], named[:12], onto)
            )
            return 2
    if head == base_sha:
        print(
            "round %s of %s: base already at HEAD %s"
            % (n, member, head[:12])
        )
        return 0
    anc_out, anc_err = git("merge-base", "--is-ancestor", base_sha, head)
    if anc_out is None and onto is None:
        msg = (
            "HEAD %s does not contain the round base %s; "
            "only a rebase onto a newer base is allowed, or name the new base: "
            "%s --onto %s"
            % (head[:12], base_sha[:12], command(batch, member, n), head[:12])
        )
        if anc_err:
            msg += " (%s)" % anc_err
        _error(msg)
        return 2
    diff_out, diff_err = git("diff", "--name-only", "--diff-filter=U")
    if diff_out is None:
        _error("git diff failed: %s" % diff_err)
        return 2
    diff_text = _decode(diff_out).strip()
    if diff_text:
        paths = [
            line.strip()
            for line in diff_text.splitlines()
            if line.strip()
        ]
        _error(
            "unmerged paths in the worktree: %s" % ", ".join(paths)
        )
        return 2
    old_base = base_sha
    fresh_steps = rnd.get("steps")
    if not isinstance(fresh_steps, dict):
        fresh_steps = {}
    fresh_steps.pop("verify", None)
    fresh_steps.pop("gates", None)
    rnd["base_sha"] = head
    rnd["steps"] = fresh_steps
    try:
        state.set_step(data, member, n, "rebase", from_sha=old_base, to_sha=head)
        state.save(batch, data)
        state.write_tracker(batch, data)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    print(
        "round %s of %s: base %s -> %s; verify and gates cleared, run pl round again"
        % (n, member, old_base[:12], head[:12])
    )
    return 0
