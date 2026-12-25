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


def _remote_argv(host, command):
    """Return the host-job argv running `command` on `host`."""
    if host.os == "windows":
        if host.shell == "powershell":
            return ["powershell", "-NoProfile", "-Command", command]
        return ["cmd", "/c", command]
    return ["sh", "-c", command]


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


def _local_argv(base, where, root_abs, worktree_abs, command):
    """Return the local-job argv running `command` for a gate."""
    if where == "root":
        return list(base) + [
            "_gate-run", "--cwd", root_abs, worktree_abs, command
        ]
    return list(base) + ["_gate-run", worktree_abs, command]


def take_up(root, batch_dir, names, member, round_n) -> dict:
    """Return {gate name: job id} for gates whose last job still counts.

    A gate counts when its stored job of this round still runs or is
    DONE with rc 0, and the worktree tree and the gate command match.
    Nothing is started, written or printed.
    """
    loaded = config.load(root)
    if loaded.errors:
        return {}
    batch = str(batch_dir)
    try:
        data = state.load(batch)
    except (state.StateError, OSError):
        return {}
    rnd = rounds.find_round(data, member, round_n)
    if not isinstance(rnd, dict):
        return {}
    steps = rnd.get("steps")
    if not isinstance(steps, dict):
        return {}
    current = steps.get("gates")
    if not isinstance(current, dict):
        return {}
    kept = current.get("jobs")
    if not isinstance(kept, dict):
        return {}
    kept_trees = current.get("trees")
    if not isinstance(kept_trees, dict):
        return {}
    worktree = rnd.get("worktree")
    if not isinstance(worktree, str) or not worktree:
        return {}
    wanted = []
    for name in names:
        job_id = kept.get(name)
        tree = kept_trees.get(name)
        if (
            isinstance(job_id, str) and job_id
            and isinstance(tree, str) and tree
        ):
            wanted.append(name)
    if not wanted:
        return {}
    members_cfg = loaded.data.get("members")
    cfg_entry: dict = {}
    if isinstance(members_cfg, dict):
        entry = members_cfg.get(member)
        if isinstance(entry, dict):
            cfg_entry = entry
    gates_cfg = cfg_entry.get("gates")
    if not isinstance(gates_cfg, dict):
        return {}
    gate_cwd = cfg_entry.get("gate_cwd")
    if not isinstance(gate_cwd, dict):
        gate_cwd = {}
    branch = rnd.get("branch")
    base_sha = rnd.get("base_sha")
    if rnd.get("host"):
        from . import remote_git as _remote_git
        from . import worktree as _wt
        found_host, _code = _wt.host_of(root, member)
        if found_host is None or found_host.name != rnd.get("host"):
            return {}
        values = {
            "{branch}": branch if isinstance(branch, str) and branch else "",
            "{worktree}": worktree,
            "{base_sha}": base_sha if isinstance(base_sha, str) and base_sha else "",
        }
        candidates: dict = {}
        for name in wanted:
            template = gates_cfg.get(name)
            if not isinstance(template, str):
                continue
            argv = _remote_argv(found_host, _expand(template, values))
            if not jobs.same_command(root, kept[name], argv, worktree):
                continue
            current_state = jobs.state(root, kept[name])
            if current_state.name == "RUNNING":
                pass
            elif current_state.name == "DONE" and current_state.rc == 0:
                pass
            else:
                continue
            candidates[name] = kept[name]
        if not candidates:
            return {}
        tree, reason = _remote_git.tree_or_error(found_host, worktree)
        if tree is None:
            raise jobs.JobError(
                "cannot fingerprint remote worktree %s: %s"
                % (worktree, reason)
            )
        return {
            name: job_id for name, job_id in candidates.items()
            if kept_trees.get(name) == tree
        }
    worktree_abs = os.path.abspath(worktree)
    cwd = os.path.abspath(str(root))
    values = {
        "{branch}": branch if isinstance(branch, str) and branch else "",
        "{worktree}": worktree_abs,
        "{base_sha}": base_sha if isinstance(base_sha, str) and base_sha else "",
    }
    base = _base_argv()
    candidates = {}
    for name in wanted:
        template = gates_cfg.get(name)
        if not isinstance(template, str):
            continue
        argv = _local_argv(
            base, gate_cwd.get(name, "worktree"), cwd,
            worktree_abs, _expand(template, values),
        )
        if not jobs.same_command(root, kept[name], argv, cwd):
            continue
        try:
            current_state = jobs.state(root, kept[name])
        except jobs.JobError:
            continue
        if current_state.name == "RUNNING":
            pass
        elif current_state.name == "DONE" and current_state.rc == 0:
            pass
        else:
            continue
        candidates[name] = kept[name]
    if not candidates:
        return {}
    tree = fingerprint.tree_fingerprint(worktree_abs)
    return {
        name: job_id for name, job_id in candidates.items()
        if kept_trees.get(name) == tree
    }


def _serial_refusal(root, member, steps, names):
    """Return why these gates of a `gates_serial` member cannot start now."""
    if len(names) > 1:
        return (
            "member %s has gates_serial: name one gate at a time, "
            "or run them all in turn with pl round" % member
        )
    step = steps.get("gates")
    kept = step.get("jobs") if isinstance(step, dict) else None
    if not isinstance(kept, dict):
        return None
    for name, job_id in sorted(kept.items()):
        if not isinstance(job_id, str) or not job_id:
            continue
        try:
            running = jobs.state(root, job_id).name == "RUNNING"
        except (jobs.JobError, OSError) as exc:
            if not jobs.on_host(root, job_id):
                continue
            return "cannot tell whether gate %s still runs: job %s: %s" % (
                name, job_id, exc
            )
        if running:
            return (
                "member %s has gates_serial and gate %s still runs; "
                "wait with: pl wait %s" % (member, name, job_id)
            )
    return None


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
    refusal = rounds.implement_refusal(steps, n, member, root)
    if refusal is not None:
        _error(refusal)
        return 2
    members_cfg = loaded.data.get("members")
    cfg_entry: dict = {}
    if isinstance(members_cfg, dict):
        entry = members_cfg.get(member)
        if isinstance(entry, dict):
            cfg_entry = entry
    if cfg_entry.get("gates_serial") is True:
        refusal = _serial_refusal(root, member, steps, names)
        if refusal is not None:
            _error(refusal)
            return 2
    host_name = rnd.get("host")
    if host_name:
        from . import remote_git as _remote_git
        from . import worktree as _wt

        found_host, host_code = _wt.host_of(root, member)
        if host_code != 0:
            return 2
        if found_host is None:
            _error(
                "round %s of %s was put for host %s, but the member is local"
                % (n, member, host_name)
            )
            return 2
        if found_host.name != host_name:
            _error(
                "round %s of %s was put for host %s, but the member is on %s"
                % (n, member, host_name, found_host.name)
            )
            return 2
        worktree = rnd.get("worktree")
        if not isinstance(worktree, str) or not worktree:
            _error(
                "worktree %s for round %s of %s is not set"
                % (worktree, n, member)
            )
            return 2
        remote_gates = cfg_entry.get("gates")
        if not isinstance(remote_gates, dict):
            remote_gates = {}
        for name in names:
            if name not in remote_gates:
                declared = (
                    ", ".join(sorted(remote_gates))
                    if remote_gates
                    else "none"
                )
                _error(
                    "unknown gate %s for member %s (declared: %s)"
                    % (name, member, declared)
                )
                return 2
        remote_cwd = cfg_entry.get("gate_cwd")
        if not isinstance(remote_cwd, dict):
            remote_cwd = {}
        for name in names:
            if remote_cwd.get(name, "worktree") == "root":
                _error(
                    "gate %s: gate_cwd root is not supported for a remote member"
                    % name
                )
                return 2
        remote_values = {
            "{branch}": rnd.get("branch"),
            "{worktree}": worktree,
            "{base_sha}": rnd.get("base_sha"),
        }
        _remote_missing = {"{branch}": "branch", "{base_sha}": "base_sha"}
        for name in names:
            command = remote_gates[name]
            for token, key in _remote_missing.items():
                if token in command:
                    value = remote_values[token]
                    if not isinstance(value, str) or not value:
                        _error(
                            "gate %s: command uses %s but round %s of %s has no %s"
                            % (name, token, n, member, key)
                        )
                        return 2
        if found_host.busy:
            start_time = time.monotonic()
            hit, err = _remote_git.busy_process(found_host, found_host.busy)
            if err:
                _error(
                    "host %s: busy check failed: %s" % (found_host.name, err)
                )
                return 2
            waited = False
            while hit and found_host.busy_wait > 0 and time.monotonic() < start_time + found_host.busy_wait * 60:
                if not waited:
                    print(
                        "waiting for host %s: process %s matches hosts.%s.busy (up to %d min)"
                        % (found_host.name, hit, found_host.name, found_host.busy_wait),
                        file=sys.stderr,
                    )
                    waited = True
                time.sleep(_BUSY_POLL_S)
                hit, err = _remote_git.busy_process(found_host, found_host.busy)
                if err:
                    _error(
                        "host %s: busy check failed: %s" % (found_host.name, err)
                    )
                    return 2
            if hit:
                if waited:
                    _error(
                        "host %s is busy: process %s matches hosts.%s.busy (waited %d min); "
                        "run pl gate again when it ends"
                        % (found_host.name, hit, found_host.name, found_host.busy_wait)
                    )
                else:
                    _error(
                        "host %s is busy: process %s matches hosts.%s.busy; "
                        "run pl gate again when it ends"
                        % (found_host.name, hit, found_host.name)
                    )
                return 2
        tree = _remote_git.tree_fingerprint(found_host, worktree)
        started: list = []
        try:
            for name in names:
                command = _expand(remote_gates[name], remote_values)
                argv = _remote_argv(found_host, command)
                job_id = jobs.start(
                    root, argv, cwd=worktree, tag="gate-%s" % name,
                    host=found_host.ssh,
                    host_os=(
                        "windows"
                        if found_host.os == "windows"
                        else "posix"
                    ),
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
            argv = _local_argv(
                base, gate_cwd.get(name, "worktree"), root_abs,
                worktree_abs, command,
            )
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
_BUSY_POLL_S = 15.0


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
