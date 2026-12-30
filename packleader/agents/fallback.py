"""Role runs with fallback to the next agent (B3c-2)."""

from __future__ import annotations

from dataclasses import dataclass

import re

from .. import jobs
from . import template


STOP_PATTERNS = (
    "unauthorized",
    "not logged in",
    "please log in",
    "invalid api key",
    "authentication failed",
    "panicked",
)

TAIL_LINES = 40
DONE_TAIL = 5
TRANSPORT_RETRY_LIMIT = 3


def classify(text, patterns, tail=TAIL_LINES) -> str | None:
    lines = [line for line in str(text).splitlines() if line.strip()]
    window = "\n".join(lines[-tail:]).lower()
    for stop in STOP_PATTERNS:
        if stop in window:
            return "stop"
    for pattern in patterns or ():
        if not pattern:
            continue
        token = str(pattern)
        if token.isdigit():
            if re.search(
                r"(?<!\d)(?<!line )(?<!:)" + re.escape(token) + r"(?!\d)",
                window,
            ):
                return "fallback"
        elif token.lower() in window:
            return "fallback"
    return None


def transport_stall(text, limit=TRANSPORT_RETRY_LIMIT) -> int:
    count = 0
    for line in reversed(str(text).splitlines()):
        if not line.strip():
            continue
        low = line.lower()
        if "transport error" in low and "retry" in low:
            count += 1
            continue
        break
    return count if count >= limit else 0


def chain(data, role) -> list[tuple[str, str | None, str | None]]:
    roles = data.get("roles") if isinstance(data, dict) else None
    table = roles.get(role) if isinstance(roles, dict) else None
    agent = table.get("agent") if isinstance(table, dict) else None
    if not isinstance(agent, str) or not agent.strip():
        raise template.AgentError(
            "roles.%s is not set (add [roles.%s] with agent = \"claude\" to .packleader/product.toml)"
            % (role, role)
        )
    model = table.get("model")
    effort = table.get("effort")
    items: list[tuple[str, str | None, str | None]] = [
        (
            agent,
            model if isinstance(model, str) and model else None,
            effort if isinstance(effort, str) and effort else None,
        )
    ]
    fallback = table.get("fallback", [])
    if not isinstance(fallback, list):
        fallback = []
    for entry in fallback:
        if not isinstance(entry, str):
            continue
        if ":" in entry:
            name, rest = entry.split(":", 1)
            items.append((name, rest or None, None))
        else:
            items.append((entry, None, None))
    return items


@dataclass(frozen=True)
class Attempt:
    agent: str
    model: str | None
    verdict: str
    job_id: str


@dataclass(frozen=True)
class RoleResult:
    outcome: str
    agent: str | None
    model: str | None
    detail: str
    attempts: tuple[Attempt, ...]


def run_role(
    root,
    data,
    role,
    form,
    *,
    workdir,
    prompt,
    task_file=None,
    tag="role",
    timeout_s=None,
    poll_s=1.0,
    host=None,
    finished=None,
) -> RoleResult:
    """Run `role` with the first agent of its chain that hits no limit.

    `finished()`, when given, is asked after an agent hit its limit; when it says
    that the work is there already, the role is DONE and no next agent starts.
    """
    def _limit_result():
        """The result when the agent had finished before its limit, else None."""
        if finished is None or not finished():
            return None
        attempts.append(Attempt(name, model, "done", res.job_id))
        return RoleResult(
            "DONE", name, model, "done by %s; it hit its limit after it had finished%s" % (name, slept), tuple(attempts)
        )

    items = chain(data, role)
    tpls = [template.resolve(name, data) for name, _, _ in items]
    attempts: list[Attempt] = []
    for index, (name, model, effort) in enumerate(items):
        tpl = tpls[index]
        def _watch(job_id):
            try:
                text = jobs.output(root, job_id)
            except Exception:
                return None
            count = transport_stall(text)
            if count:
                return "%d model turns in a row failed with a transport error" % count
            return None
        try:
            extra: dict = {}
            if host is not None:
                extra["host"] = host
            res = template.run_and_wait(
                root,
                tpl,
                form,
                workdir=workdir,
                prompt=prompt,
                model=model,
                effort=effort,
                task_file=task_file,
                tag=tag,
                timeout_s=timeout_s,
                poll_s=poll_s,
                watch=_watch,
                **extra,
            )
        except (template.AgentError, jobs.JobError, OSError) as exc:
            attempts.append(Attempt(name, model, "error", ""))
            return RoleResult(
                "FAILED", name, model, "%s: %s" % (name, exc), tuple(attempts)
            )
        slept = template.slept_note(res)
        slept = "; " + slept if slept else ""
        if res.stopped_by is not None:
            attempts.append(Attempt(name, model, "unreachable", res.job_id))
            if index < len(items) - 1:
                continue
            detail = "%s: stopped after %s; the model endpoint looks unreachable, check the network or the provider and run again" % (name, res.stopped_by)
            if res.state == "RUNNING":
                detail += " (job %s could not be stopped)" % res.job_id
            return RoleResult("FAILED", name, model, detail, tuple(attempts))
        if res.state == "LOST":
            # No next agent: it would edit the same files as the job that may still run.
            attempts.append(Attempt(name, model, "lost", res.job_id))
            detail = (
                "%s: lost the connection to the host (%s); job %s may still be running there: "
                "wait for it with `pl wait %s` or stop it with `pl job stop %s` before another round"
                % (name, res.detail, res.job_id, res.job_id, res.job_id)
            )
            return RoleResult("FAILED", name, model, detail, tuple(attempts))
        if res.timed_out:
            attempts.append(Attempt(name, model, "timeout", res.job_id))
            if res.state == "RUNNING":
                detail = "%s timed out and could not be stopped (job %s)" % (
                    name,
                    res.job_id,
                )
            else:
                detail = "%s timed out" % name
            return RoleResult("FAILED", name, model, detail, tuple(attempts))
        if res.state == "DONE" and res.rc == 0:
            try:
                out = jobs.output(root, res.job_id)
            except (template.AgentError, jobs.JobError, OSError) as exc:
                attempts.append(Attempt(name, model, "error", res.job_id))
                return RoleResult(
                    "FAILED", name, model, "%s: %s" % (name, exc), tuple(attempts)
                )
            verdict0 = classify(out, tpl.fallback_patterns, tail=DONE_TAIL)
            if verdict0 == "stop":
                attempts.append(Attempt(name, model, "stop", res.job_id))
                return RoleResult(
                    "FAILED",
                    name,
                    model,
                    "%s: auth or crash in output; owner must act" % name,
                    tuple(attempts),
                )
            if verdict0 == "fallback":
                ended = _limit_result()
                if ended is not None:
                    return ended
                attempts.append(Attempt(name, model, "fallback", res.job_id))
                continue
            attempts.append(Attempt(name, model, "done", res.job_id))
            detail = "done by %s" % name
            if index > 0:
                detail += " after fallback"
            return RoleResult("DONE", name, model, detail + slept, tuple(attempts))
        try:
            out = jobs.output(root, res.job_id)
        except (template.AgentError, jobs.JobError, OSError) as exc:
            attempts.append(Attempt(name, model, "error", res.job_id))
            return RoleResult(
                "FAILED", name, model, "%s: %s" % (name, exc), tuple(attempts)
            )
        verdict = classify(out, tpl.fallback_patterns)
        if verdict == "stop":
            attempts.append(Attempt(name, model, "stop", res.job_id))
            return RoleResult(
                "FAILED",
                name,
                model,
                "%s: auth or crash in output; owner must act" % name,
                tuple(attempts),
            )
        if verdict is None:
            attempts.append(Attempt(name, model, "failed", res.job_id))
            count = transport_stall(out)
            detail = "%s failed (state %s, rc %s)" % (name, res.state, res.rc)
            if res.state == "DIED":
                detail += ": the job ended with no exit code (%s)" % (res.detail or "no reason known")
                if host is None:
                    detail += ", see .packleader/jobs/%s.out in the project" % res.job_id
            if count:
                detail += "; its last %d model turns failed with a transport error: the model endpoint looks unreachable" % count
            return RoleResult(
                "FAILED",
                name,
                model,
                detail + slept,
                tuple(attempts),
            )
        ended = _limit_result()
        if ended is not None:
            return ended
        attempts.append(Attempt(name, model, "fallback", res.job_id))
    last_name, last_model, _ = items[-1]
    return RoleResult(
        "FAILED",
        last_name,
        last_model,
        "%s hit a limit and no fallback is left" % last_name,
        tuple(attempts),
    )
