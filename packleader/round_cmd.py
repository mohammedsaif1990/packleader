"""Run gate, verify and commit for an implemented round in one call (BL-61)."""

from __future__ import annotations

import sys

from . import config, gate, jobs, verify, commit
from .pipeline import rounds, state


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def run(root, batch_dir, message, member=None, round_n=None, poll_s=10.0,
        no_red=False, no_commit=False) -> int:
    """Gate, verify and commit one implemented round; return the exit code."""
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
        member, n, _rnd = rounds.resolve(data, batch, member, round_n)
    except rounds.RoundError as exc:
        _error(exc)
        return 2
    members_cfg = loaded.data.get("members")
    cfg_entry: dict = {}
    if isinstance(members_cfg, dict):
        entry = members_cfg.get(member)
        if isinstance(entry, dict):
            cfg_entry = entry
    gates_cfg = cfg_entry.get("gates")
    if not isinstance(gates_cfg, dict):
        gates_cfg = {}
    declared = sorted(gates_cfg)
    if not declared:
        print("round: gates none")
    else:
        rc = gate.start(root, batch, declared, member=member, round_n=n)
        if rc != 0:
            print("round: stopped at gates (rc %d)" % rc)
            return rc
        try:
            data = state.load(batch)
        except (state.StateError, OSError) as exc:
            _error(exc)
            return 2
        jobs_map: dict = {}
        rnd = rounds.find_round(data, member, n)
        if isinstance(rnd, dict):
            steps = rnd.get("steps")
            if isinstance(steps, dict):
                gates_step = steps.get("gates")
                if isinstance(gates_step, dict):
                    kept = gates_step.get("jobs")
                    if isinstance(kept, dict):
                        jobs_map = kept
        failures = 0
        for name in declared:
            job_id = jobs_map.get(name)
            if not isinstance(job_id, str) or not job_id:
                print("round: gate %s DIED rc -" % name)
                failures += 1
                continue
            try:
                for _event in jobs.watch(
                    root, job_id, poll_s=poll_s, silent_min=float("inf")
                ):
                    pass
            except (jobs.JobError, OSError):
                pass
            try:
                current = jobs.state(root, job_id)
            except (jobs.JobError, OSError):
                current = None
            if (
                current is not None
                and current.name == "DONE"
                and current.rc == 0
            ):
                continue
            if current is None:
                kind = "DIED"
                rc_text = "-"
            else:
                kind = current.name
                rc_text = str(current.rc) if current.rc is not None else "-"
            print("round: gate %s %s rc %s" % (name, kind, rc_text))
            try:
                text = jobs.output(root, job_id)
            except (jobs.JobError, OSError):
                text = ""
            if text:
                lines = [
                    line for line in text.splitlines() if line.strip()
                ][-20:]
                for line in lines:
                    print("  | %s" % line)
            failures += 1
        if failures:
            print("round: stopped at gates (rc 1)")
            return 1
        print("round: gates ok (%d gates)" % len(declared))
    rc = verify.run(root, batch, member=member, round_n=n, no_red=no_red)
    if rc != 0:
        print("round: stopped at verify (rc %d)" % rc)
        return rc
    if no_commit:
        print("round: commit skipped")
    else:
        rc = commit.run(root, batch, message, member=member, round_n=n)
        if rc != 0:
            print("round: stopped at commit (rc %d)" % rc)
            return rc
    if no_commit:
        print("round: ok (not committed)")
        return 0
    try:
        fresh = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    sha = None
    rnd = rounds.find_round(fresh, member, n)
    if isinstance(rnd, dict):
        steps = rnd.get("steps")
        if isinstance(steps, dict):
            commit_step = steps.get("commit")
            if isinstance(commit_step, dict):
                value = commit_step.get("sha")
                if isinstance(value, str) and value:
                    sha = value
    if sha is None:
        print("round: ok")
        return 0
    print("round: ok %s" % sha[:12])
    return 0
