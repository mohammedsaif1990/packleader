"""Role runs with fallback to the next agent (B3c-2)."""

from __future__ import annotations

from dataclasses import dataclass

from .. import jobs
from . import template


STOP_PATTERNS = ("unauthorized", "not logged in", "login", "panicked", "fatal:")


def classify(text, patterns) -> str | None:
    lowered = str(text).lower()
    for stop in STOP_PATTERNS:
        if stop in lowered:
            return "stop"
    for pattern in patterns or ():
        if not pattern:
            continue
        if str(pattern).lower() in lowered:
            return "fallback"
    return None


def chain(data, role) -> list[tuple[str, str | None, str | None]]:
    roles = data.get("roles") if isinstance(data, dict) else None
    table = roles.get(role) if isinstance(roles, dict) else None
    agent = table.get("agent") if isinstance(table, dict) else None
    if not isinstance(agent, str) or not agent.strip():
        raise template.AgentError("roles.%s is not set" % role)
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
) -> RoleResult:
    items = chain(data, role)
    attempts: list[Attempt] = []
    for index, (name, model, effort) in enumerate(items):
        tpl = template.resolve(name, data)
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
        )
        if res.timed_out:
            attempts.append(Attempt(name, model, "timeout", res.job_id))
            return RoleResult(
                "FAILED", name, model, "%s timed out" % name, tuple(attempts)
            )
        if res.state == "DONE" and res.rc == 0:
            attempts.append(Attempt(name, model, "done", res.job_id))
            detail = "done by %s" % name
            if index > 0:
                detail += " after fallback"
            return RoleResult("DONE", name, model, detail, tuple(attempts))
        verdict = classify(jobs.output(root, res.job_id), tpl.fallback_patterns)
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
            return RoleResult(
                "FAILED",
                name,
                model,
                "%s failed (state %s, rc %s)" % (name, res.state, res.rc),
                tuple(attempts),
            )
        attempts.append(Attempt(name, model, "fallback", res.job_id))
    last_name, last_model, _ = items[-1]
    return RoleResult(
        "FAILED",
        last_name,
        last_model,
        "%s hit a limit and no fallback is left" % last_name,
        tuple(attempts),
    )
