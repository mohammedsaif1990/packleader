"""Round lookup and resolution shared by `implement` and `gate` (B5b-1)."""

from __future__ import annotations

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


def implement_refusal(steps, n, member):
    """Return the text that refuses a round whose implement step is not done, else None.

    `steps` is the round's `steps` dict. A missing step, an outcome of FAILED
    and an outcome of RUNNING refuse; every other step (no outcome, DONE)
    passes, as it did before.
    """
    if "implement" not in steps:
        return (
            "round %s of %s has no implement; run pl implement first"
            % (n, member)
        )
    current = steps["implement"]
    outcome = current.get("outcome") if isinstance(current, dict) else None
    if outcome == "FAILED":
        return (
            "round %s of %s: the implement step FAILED; "
            "run pl implement again to retry it, or pl implement "
            "--accept to keep work you have checked" % (n, member)
        )
    if outcome == "RUNNING":
        job = current.get("job")
        tail = " (job %s)" % job if isinstance(job, str) and job != "" else ""
        return (
            "round %s of %s: the implement step is still RUNNING%s; "
            "wait for it to end" % (n, member, tail)
        )
    return None
