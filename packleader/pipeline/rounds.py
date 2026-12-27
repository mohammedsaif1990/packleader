"""Round lookup and resolution shared by `implement` and `gate` (B5b-1)."""

from __future__ import annotations

from .. import jobs
from .state import last_round


class RoundError(Exception):
    """Bad member, round, or batch selection."""


def find_round(data, member, n):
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


def resolve(data, batch, member, round_n):
    """Resolve `(member, n, rnd)`; raise `RoundError` with the CLI text."""
    members = data.get("members")
    if not isinstance(members, dict):
        members = {}
    if member is None:
        keys = sorted(members)
        if not keys:
            raise RoundError("no rounds in %s; run pl put first" % batch)
        if len(keys) > 1:
            raise RoundError(
                "--member is required (members in this batch: %s)"
                % ", ".join(keys)
            )
        member = keys[0]
    elif member not in members:
        raise RoundError("no rounds for member %s in %s" % (member, batch))
    if round_n is None:
        rnd = last_round(data, member)
        if rnd is None:
            raise RoundError("no rounds for member %s in %s" % (member, batch))
        n = rnd.get("n")
    else:
        n = round_n
        rnd = find_round(data, member, n)
        if rnd is None:
            raise RoundError("no round %s for member %s" % (n, member))
    return (member, n, rnd)


def unproven_before(data, member, n):
    """Return the numbers of the rounds before round `n` whose work is still in its diff, newest first.

    They have its worktree, its host and its base commit (or the one it had before a rebase).
    Left out: a round whose implement step is not done, or whose tests `verify` has already seen red.
    """
    rnd = find_round(data, member, n)
    bases = [rnd.get("base_sha"), ((rnd.get("steps") or {}).get("rebase") or {}).get("from_sha")]
    found = []
    for k in range(n - 1, 0, -1):
        old = find_round(data, member, k)
        if old is None:
            continue
        base = old.get("base_sha")
        if not base or base not in bases or any(old.get(key) != rnd.get(key) for key in ("worktree", "host")):
            break
        steps = old.get("steps") or {}
        red = (steps.get("verify") or {}).get("red_on_base") or {}
        if implement_refusal(steps, k, member) is None and not red.get("ok"):
            found.append(k)
    return found


def ended_try(root, earlier):
    """Return the detail for an implement step still RUNNING whose job has ended, else None.

    The job ends by recording DONE or FAILED. A job that ended without
    recording (stopped, killed, restarted machine) leaves the step RUNNING.
    A job that is alive, unknown or not recorded counts as not ended.
    """
    if not isinstance(earlier, dict) or earlier.get("outcome") != "RUNNING":
        return None
    job = earlier.get("job")
    if not isinstance(job, str) or job == "":
        return None
    try:
        current = jobs.state(root, job)
    except (jobs.JobError, OSError):
        return None
    if current.name == "DIED":
        return "job %s died before it finished (%s)" % (job, current.detail)
    if current.name == "DONE":
        return (
            "job %s ended (exit code %s) without recording its result"
            % (job, current.rc)
        )
    return None


def _accept_note(n, member) -> str:
    """What `--accept` needs, said wherever it is offered."""
    return " (--accept needs the report .packleader/run/report_%s_r%s.md; write it first if there is none)" % (
        member, n
    )


def implement_refusal(steps, n, member, root=None):
    """Return the text that refuses a round whose implement step is not done, else None.

    `steps` is the round's `steps` dict. A missing step, an outcome of FAILED
    and an outcome of RUNNING refuse; every other step (no outcome, DONE)
    passes, as it did before. With `root`, a RUNNING step whose job has ended
    is named as FAILED, with what to run instead of waiting.
    """
    if "implement" not in steps:
        return (
            "round %s of %s has no implement; run pl implement first"
            % (n, member)
        )
    current = steps["implement"]
    outcome = current.get("outcome") if isinstance(current, dict) else None
    ended = ended_try(root, current) if root is not None else None
    if ended is not None:
        return (
            "round %s of %s: the implement step FAILED (%s); "
            "run pl implement again to retry it, or pl implement "
            "--accept to keep work you have checked" % (n, member, ended)
        ) + _accept_note(n, member)
    if outcome == "FAILED":
        return (
            "round %s of %s: the implement step FAILED; "
            "run pl implement again to retry it, or pl implement "
            "--accept to keep work you have checked" % (n, member)
        ) + _accept_note(n, member)
    if outcome == "RUNNING":
        job = current.get("job")
        tail = " (job %s)" % job if isinstance(job, str) and job != "" else ""
        return (
            "round %s of %s: the implement step is still RUNNING%s; "
            "wait for it to end" % (n, member, tail)
        )
    return None
