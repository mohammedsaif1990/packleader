"""Run the implementer role detached on a put round, with fallback (B5a-4)."""

from __future__ import annotations

import os
import shutil
import sys

from . import config, install_check, jobs
from .agents import fallback, template
from .pipeline import state


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _find_round(data, member, n):
    """Return the round dict numbered `n` for `member`, or `None`."""
    members = data.get("members")
    if not isinstance(members, dict):
        return None
    entry = members.get(member)
    if not isinstance(entry, dict):
        return None
    rounds = entry.get("rounds")
    if not isinstance(rounds, list):
        return None
    for rnd in rounds:
        if not isinstance(rnd, dict):
            continue
        num = rnd.get("n")
        if isinstance(num, bool) or not isinstance(num, int):
            continue
        if num == n:
            return rnd
    return None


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
    members = data.get("members")
    if not isinstance(members, dict):
        members = {}
    if member is None:
        keys = sorted(members)
        if not keys:
            _error("no rounds in %s; run pl put first" % batch)
            return 2
        if len(keys) > 1:
            _error(
                "--member is required (members in this batch: %s)"
                % ", ".join(keys)
            )
            return 2
        member = keys[0]
    elif member not in members:
        _error("no rounds for member %s in %s" % (member, batch))
        return 2
    if round_n is None:
        rnd = state.last_round(data, member)
        if rnd is None:
            _error("no rounds for member %s in %s" % (member, batch))
            return 2
        n = rnd.get("n")
    else:
        n = round_n
        rnd = _find_round(data, member, n)
        if rnd is None:
            _error("no round %s for member %s" % (n, member))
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
    workdir = rnd.get("worktree") or root
    try:
        prompt = template.implementer_prompt(brief_rel, report_rel)
        res = fallback.run_role(
            root, loaded.data, "implementer", "rw",
            workdir=workdir, prompt=prompt, tag="implementer",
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
