"""Commit one implemented, verified, gated round (`pl commit`, B5b-4)."""

from __future__ import annotations

import os
import re
import sys
import tempfile

from . import config, fingerprint, jobs, locks, rebase, remote_git
from .pipeline import rounds, state
from .verify import _git_bytes

TRAILER_LINE_RE = re.compile(r"^[A-Za-z0-9-]+: \S")

PUSH_FAILED = 3


def with_trailer(message, trailer):
    """Return message with each line of trailer it lacks added at its end."""
    if trailer is None:
        return message
    wanted = [line.strip() for line in trailer.splitlines() if line.strip()]
    have = {line.strip() for line in message.splitlines()}
    missing = [line for line in wanted if line not in have]
    if not missing:
        return message
    body = message.rstrip()
    paragraphs = body.split("\n\n")
    if len(paragraphs) > 1 and all(
        TRAILER_LINE_RE.match(line) for line in paragraphs[-1].splitlines()
    ):
        sep = "\n"
    else:
        sep = "\n\n"
    return body + sep + "\n".join(missing) + "\n"


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _short(sha):
    return sha[:12]


def _decode(raw):
    return raw.decode("utf-8", errors="replace")


def run(root, batch_dir, message, member=None, round_n=None, push=False) -> int:
    """Commit the round worktree; return the process exit code."""
    if not isinstance(message, str) or not message.strip():
        _error("commit message is empty")
        return 2
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    message = with_trailer(message, config.commit_trailer(loaded.data))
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
        from . import remote_git as _commit_remote_git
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
            body, err = _commit_remote_git.run_git(host, worktree, *args)
            if body is None:
                return (None, err)
            return (body.encode("utf-8"), "")
        return _git_bytes(worktree, *args)

    # a remote worktree is not changed by the tool-folder exclusion
    tool_spec = () if remote else fingerprint.TOOL_PATHSPEC
    add_spec = () if remote else fingerprint.add_pathspec(worktree)
    base_sha = rnd.get("base_sha")
    if not isinstance(base_sha, str) or not base_sha:
        _error("round %s of %s has no base commit" % (n, member))
        return 2
    refused: list = []
    head_out, head_err = git("rev-parse", "HEAD")
    if head_out is None:
        refused.append("HEAD unreadable: %s" % head_err)
        head = None
    else:
        head = _decode(head_out).strip()
        if head != base_sha:
            moved = "HEAD moved after put (HEAD %s, base %s)" % (
                _short(head), _short(base_sha)
            )
            kind, own = rebase.head_moved(git, base_sha, head)
            if kind in rebase.MOVED:
                moved += (
                    "; the worktree was moved %s: run %s, then pl round again"
                    % (rebase.MOVED[kind], rebase.command(batch, member, n, head if kind == "off" else None))
                )
            elif kind == "own":
                moved += "; made in the worktree, not by pl commit: %s" % own
            refused.append(moved)
    verify_step = steps.get("verify")
    if not isinstance(verify_step, dict):
        refused.append("verify has not run")
    elif verify_step.get("outcome") != "ok":
        refused.append("verify outcome is %s" % verify_step.get("outcome"))
    members_cfg = loaded.data.get("members")
    cfg_entry: dict = {}
    if isinstance(members_cfg, dict):
        entry = members_cfg.get(member)
        if isinstance(entry, dict):
            cfg_entry = entry
    gates_cfg = cfg_entry.get("gates")
    if not isinstance(gates_cfg, dict):
        gates_cfg = {}
    gates_step = steps.get("gates")
    ran: dict = {}
    if isinstance(gates_step, dict):
        jobs_map = gates_step.get("jobs")
        if isinstance(jobs_map, dict):
            ran = jobs_map
    if gates_cfg:
        for name in sorted(ran):
            if name not in gates_cfg:
                print("NOTE gate %s is no longer in the config of %s; its result is ignored" % (name, member))
        ran = {name: job for name, job in ran.items() if name in gates_cfg}
    for name in sorted(gates_cfg):
        if name not in ran:
            refused.append("gate %s did not run; run it alone with: pl gate %s %s --member %s --round %s" % (name, batch, name, member, n))
    for name in sorted(ran):
        try:
            current = jobs.state(root, ran[name])
        except jobs.JobError as exc:
            refused.append("gate %s: %s" % (name, exc))
            continue
        if current.name != "DONE" or current.rc != 0:
            rc = "-" if current.rc is None else current.rc
            refused.append("gate %s: %s rc %s" % (name, current.name, rc))
    recorded_verify = None
    if isinstance(verify_step, dict):
        value = verify_step.get("tree")
        if isinstance(value, str):
            recorded_verify = value
    recorded_gates: dict = {}
    if isinstance(gates_step, dict):
        trees = gates_step.get("trees")
        if isinstance(trees, dict):
            for name in ran:
                value = trees.get(name)
                if isinstance(value, str):
                    recorded_gates[name] = value
    if recorded_verify is not None or recorded_gates:
        if remote:
            current = remote_git.tree_fingerprint(host, worktree)
        else:
            current = fingerprint.tree_fingerprint(worktree)
        if current is None:
            refused.append(
                "tree fingerprint unreadable (verify and gates cannot be checked)"
            )
        else:
            if recorded_verify is not None and current != recorded_verify:
                refused.append(
                    "verify ran on an older tree "
                    "(changed after verify; run pl verify again)"
                )
            endings_cache: dict = {}
            for name in sorted(ran):
                recorded = recorded_gates.get(name)
                if isinstance(recorded, str) and current != recorded:
                    if recorded not in endings_cache:
                        same, _err = git("diff", "--quiet", "--ignore-cr-at-eol", recorded, current)
                        endings_cache[recorded] = same is not None
                    if endings_cache[recorded]:
                        print("NOTE gate %s ran on a tree that differs only in line endings; accepted" % name)
                    else:
                        refused.append(
                            "gate %s ran on an older tree "
                            "(changed after the gate; run pl gate %s again)"
                            % (name, name)
                        )
    status_out, status_err = git(
        "-c", "core.quotepath=false", "status", "--porcelain",
        *tool_spec
    )
    if status_out is None:
        refused.append("git status failed: %s" % status_err)
    elif not _decode(status_out).strip():
        refused.append("nothing to commit")
    if refused:
        for text in refused:
            print("REFUSED %s" % text)
        print("commit: refused")
        return 1
    if remote:
        lock = None
    else:
        try:
            lock = locks.gate_lock(worktree)
        except locks.LockBusy as exc:
            print("REFUSED worktree busy: %s" % exc)
            print("commit: refused")
            return 1
    try:
        add_out, add_err = git(
            "add", "-A", *add_spec
        )
        if add_out is None:
            print("FAIL add: %s" % add_err)
            print("commit: fail")
            return 1
        if remote:
            remote_path = remote_git.join(
                worktree,
                ".packleader/run/commit_msg_%s_r%s.txt" % (member, n),
            )
            fd, tmp_path = tempfile.mkstemp()
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(
                        message if message.endswith("\n") else message + "\n"
                    )
                up_err = remote_git.upload(host, tmp_path, remote_path)
                if up_err is not None:
                    print("FAIL upload message: %s" % up_err)
                    print("NOTE nothing was committed; run pl commit again when the host answers")
                    print("commit: fail")
                    return 1
                commit_out, commit_err = git(
                    "commit", "-q", "-F", remote_path
                )
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        else:
            commit_out, commit_err = git(
                "commit", "-q", "-m", message
            )
        if commit_out is None:
            print("FAIL commit: %s" % commit_err)
            print("commit: fail")
            return 1
        new_out, _new_err = git("rev-parse", "HEAD")
        new_head = None if new_out is None else _decode(new_out).strip()
        if new_head is None or new_head == head:
            print("FAIL HEAD did not move")
            print("commit: fail")
            return 1
        clean_out, _clean_err = git(
            "-c", "core.quotepath=false", "status", "--porcelain",
            *tool_spec
        )
        if clean_out is None or _decode(clean_out).strip():
            if clean_out is None:
                first = ""
            else:
                first = _decode(clean_out).splitlines()[0]
            print("FAIL tree not clean after commit: %s" % first)
            print("commit: fail")
            return 1
    finally:
        if lock is not None:
            lock.release()
    try:
        fresh = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    try:
        state.set_step(fresh, member, n, "commit", sha=new_head)
        state.save(batch, fresh)
        state.write_tracker(batch, fresh)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    print("commit: ok %s" % _short(new_head))
    if push:
        out, err = git("push", "-u", "origin", "HEAD")
        if out is None:
            if err:
                print("push: fail %s" % err)
            else:
                print("push: fail")
            print(
                "commit stays in the worktree; push it by hand with:"
                " git push -u origin HEAD"
            )
            return PUSH_FAILED
        branch = rnd.get("branch")
        if not isinstance(branch, str) or not branch:
            branch = "HEAD"
        print("push: ok %s" % branch)
    return 0
