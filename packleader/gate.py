"""Run a member's gates detached in the round worktree (B5b-1)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from . import config, fingerprint, install_check, jobs
from . import locks
from .pipeline import rounds, state


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _expand(command, values):
    text = command
    for token, value in values.items():
        if token in text:
            text = text.replace(token, value)
    return text


def _base_argv():
    """Return `[pl]` when installed, else `[python, -m, packleader]`."""
    if install_check.status() == "release":
        pl_path = shutil.which("pl")
        if pl_path:
            return [pl_path]
    return [sys.executable, "-m", "packleader"]


def _store(batch, member, n, started, tree=None) -> bool:
    """Reload the state and store the `gates` step merged; `False` on error."""
    try:
        data = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return False
    earlier: dict = {}
    earlier_trees: dict = {}
    rnd = rounds.find_round(data, member, n)
    if rnd is not None:
        steps = rnd.get("steps")
        if isinstance(steps, dict):
            current = steps.get("gates")
            if isinstance(current, dict):
                kept = current.get("jobs")
                if isinstance(kept, dict):
                    earlier = dict(kept)
                kept_trees = current.get("trees")
                if isinstance(kept_trees, dict):
                    earlier_trees = dict(kept_trees)
    merged = dict(earlier)
    for name, job_id in started:
        merged[name] = job_id
    merged_trees = dict(earlier_trees)
    for name, job_id in started:
        if isinstance(tree, str):
            merged_trees[name] = tree
        else:
            merged_trees.pop(name, None)
    try:
        state.set_step(data, member, n, "gates", jobs=merged, trees=merged_trees)
        state.save(batch, data)
        state.write_tracker(batch, data)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return False
    return True


def start(root, batch_dir, names, member=None, round_n=None) -> int:
    """Start a member's gates detached on an implemented round; exit code."""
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
    if "implement" not in steps:
        _error(
            "round %s of %s has no implement; run pl implement first"
            % (n, member)
        )
        return 2
    members_cfg = loaded.data.get("members")
    cfg_entry: dict = {}
    if isinstance(members_cfg, dict):
        entry = members_cfg.get(member)
        if isinstance(entry, dict):
            cfg_entry = entry
    host = cfg_entry.get("host")
    if host is not None and host != "local":
        _error(
            "member %s is on host %s; pl gate runs local members only"
            % (member, host)
        )
        return 2
    gates_cfg = cfg_entry.get("gates")
    if not isinstance(gates_cfg, dict):
        gates_cfg = {}
    for name in names:
        if name not in gates_cfg:
            declared = ", ".join(sorted(gates_cfg)) if gates_cfg else "none"
            _error(
                "unknown gate %s for member %s (declared: %s)"
                % (name, member, declared)
            )
            return 2
    worktree = rnd.get("worktree")
    if not isinstance(worktree, str) or not os.path.isdir(worktree):
        _error(
            "worktree %s for round %s of %s is not a directory"
            % (worktree, n, member)
        )
        return 2
    root_abs = os.path.abspath(str(root))
    worktree_abs = os.path.abspath(worktree)
    tree = fingerprint.tree_fingerprint(worktree_abs)
    base = _base_argv()
    gate_cwd = cfg_entry.get("gate_cwd")
    if not isinstance(gate_cwd, dict):
        gate_cwd = {}
    values = {
        "{branch}": rnd.get("branch"),
        "{worktree}": worktree_abs,
        "{base_sha}": rnd.get("base_sha"),
    }
    _missing_key = {"{branch}": "branch", "{base_sha}": "base_sha"}
    for name in names:
        command = gates_cfg[name]
        for token, key in _missing_key.items():
            if token in command:
                value = values[token]
                if not isinstance(value, str) or not value:
                    _error(
                        "gate %s: command uses %s but round %s of %s has no %s"
                        % (name, token, n, member, key)
                    )
                    return 2
    started: list = []
    try:
        for name in names:
            command = _expand(gates_cfg[name], values)
            if gate_cwd.get(name, "worktree") == "root":
                argv = list(base) + [
                    "_gate-run", "--cwd", root_abs, worktree_abs, command
                ]
            else:
                argv = list(base) + ["_gate-run", worktree_abs, command]
            job_id = jobs.start(
                root, argv, cwd=root_abs, tag="gate-%s" % name
            )
            started.append((name, job_id))
    except (jobs.JobError, OSError) as exc:
        _store(batch, member, n, started, tree)
        _error(exc)
        return 2
    if not _store(batch, member, n, started, tree):
        return 2
    for name, job_id in started:
        print("job=%s gate=%s" % (job_id, name))
    print("wait with: pl wait %s" % " ".join(job for _, job in started))
    return 0


_LOCK_POLL_S = 1.0


def gate_run(worktree, command, cwd=None) -> int:
    """Run one gate `command` in `worktree` under the gate lock; exit code."""
    waited = False
    while True:
        try:
            lock = locks.gate_lock(worktree)
            break
        except locks.LockBusy as exc:
            if str(exc) == "implementer running in this worktree":
                _error("gate lock busy: %s" % exc)
                return 3
            if not waited:
                print("waiting for gate lock: %s" % exc, file=sys.stderr)
                waited = True
            time.sleep(_LOCK_POLL_S)
    try:
        proc = subprocess.run(
            command, shell=True, cwd=cwd if cwd is not None else worktree
        )
        return proc.returncode
    finally:
        lock.release()
