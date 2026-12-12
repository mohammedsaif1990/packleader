"""Run the implementer role detached on a put round, with fallback (B5a-4)."""

from __future__ import annotations

import os
import shutil
import sys

from . import config, install_check, jobs
from .agents import fallback, template
from .pipeline import rounds, state


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


_find_round = rounds.find_round


def _record(batch, member, n, outcome, agent, model, detail, attempts) -> bool:
    """Reload the state and store the `implement` step; `False` on error."""
    try:
        data = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return False
    earlier: dict = {}
    rnd = _find_round(data, member, n)
    if rnd is not None:
        steps = rnd.get("steps")
        if isinstance(steps, dict):
            current = steps.get("implement")
            if isinstance(current, dict):
                earlier = {
                    key: value
                    for key, value in current.items()
                    if key != "at"
                }
    fields = dict(earlier)
    fields.update(
        outcome=outcome,
        agent=agent,
        model=model,
        detail=detail,
        attempts=attempts,
    )
    try:
        state.set_step(data, member, n, "implement", **fields)
        state.save(batch, data)
        state.write_tracker(batch, data)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return False
    return True


def start(root, batch_dir, member=None, round_n=None) -> int:
    """Start a detached implementer run on a put round; return exit code."""
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    try:
        fallback.chain(loaded.data, "implementer")
    except template.AgentError as exc:
        _error(exc)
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
    if "put" not in steps:
        _error("round %s of %s has no put; run pl put first" % (n, member))
        return 2
    if "implement" in steps:
        _error(
            "round %s of %s was already implemented; "
            "put the brief again for a new round" % (n, member)
        )
        return 2
    root_abs = os.path.abspath(str(root))
    batch_abs = os.path.abspath(batch)
    pl_path = None
    if install_check.status() == "release":
        pl_path = shutil.which("pl")
    if pl_path:
        argv = [
            pl_path, "_role-run", batch_abs, member, str(n),
            "--root", root_abs,
        ]
    else:
        argv = [
            sys.executable, "-m", "packleader", "_role-run",
            batch_abs, member, str(n), "--root", root_abs,
        ]
    try:
        job_id = jobs.start(root, argv, cwd=root_abs, tag="implement")
    except (jobs.JobError, OSError) as exc:
        _error(exc)
        return 2
    try:
        data = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    rnd = _find_round(data, member, n)
    if rnd is None:
        _error("no round %s for member %s" % (n, member))
        return 2
    steps = rnd.get("steps")
    if not isinstance(steps, dict):
        steps = {}
    try:
        if "implement" in steps:
            current = steps["implement"]
            if isinstance(current, dict):
                fields = {
                    key: value
                    for key, value in current.items()
                    if key != "at"
                }
            else:
                fields = {}
            fields["job"] = job_id
            state.set_step(data, member, n, "implement", **fields)
        else:
            state.set_step(
                data, member, n, "implement",
                job=job_id, outcome="RUNNING",
            )
        state.save(batch, data)
        state.write_tracker(batch, data)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    print("job=%s" % job_id)
    print(
        "implementing round %s of %s; wait with: pl wait %s"
        % (n, member, job_id)
    )
    return 0


def role_run(root, batch_dir, member, round_n) -> int:
    """Run the implementer role on round `round_n`; return the exit code."""
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    try:
        fallback.chain(loaded.data, "implementer")
    except template.AgentError as exc:
        _error(exc)
        return 2
    batch = str(batch_dir)
    try:
        data = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    members = data.get("members")
    if not isinstance(members, dict) or member not in members:
        _error("no rounds for member %s in %s" % (member, batch))
        return 2
    n = round_n
    rnd = _find_round(data, member, n)
    if rnd is None:
        _error("no round %s for member %s" % (n, member))
        return 2
    steps = rnd.get("steps")
    if not isinstance(steps, dict):
        steps = {}
    put = steps.get("put")
    if "put" not in steps or not isinstance(put, dict) or not put.get("dest"):
        _error("round %s of %s has no put; run pl put first" % (n, member))
        return 2
    brief_rel = put.get("dest")
    report_rel = ".packleader/run/report_%s_r%s.md" % (member, n)
    host_name = rnd.get("host")
    host_kw: dict = {}
    if host_name:
        from . import worktree

        found_host, host_code = worktree.host_of(root, member)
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
        host_kw["host"] = found_host
    workdir = rnd.get("worktree") or root
    try:
        prompt = template.implementer_prompt(brief_rel, report_rel)
        res = fallback.run_role(
            root, loaded.data, "implementer", "rw",
            workdir=workdir, prompt=prompt, tag="implementer",
            **host_kw,
        )
    except (template.AgentError, jobs.JobError, OSError) as exc:
        _record(batch, member, n, "FAILED", None, None, str(exc), [])
        print("FAILED %s" % exc)
        return 1
    attempts = [
        {
            "agent": item.agent,
            "model": item.model,
            "verdict": item.verdict,
            "job": item.job_id,
        }
        for item in res.attempts
    ]
    stored = _record(
        batch, member, n, res.outcome, res.agent, res.model,
        res.detail, attempts,
    )
    print("%s %s" % (res.outcome, res.detail))
    if not stored:
        return 1
    return 0 if res.outcome == "DONE" else 1
