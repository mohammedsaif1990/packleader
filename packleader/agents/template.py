"""Agent template engine: argv/env rendering, prompts and runs (B3a)."""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass

from .. import jobs


class AgentError(RuntimeError):
    pass


@dataclass(frozen=True)
class AgentTemplate:
    name: str
    rw: tuple[str, ...]
    ro: tuple[str, ...] | None
    model: str
    effort: str
    env: tuple[tuple[str, str], ...]
    status: str
    fallback_patterns: tuple[str, ...]
    timeout_s: int
    host: str | None = None


_PLACEHOLDER_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
_SINGLE_RE = re.compile(r"\A\{[A-Za-z_][A-Za-z0-9_]*\}\Z")
_DRIVE_RE = re.compile(r"\A[A-Za-z]:")

IMPLEMENTER_PROMPT = (
    "Read {brief_rel} and do exactly what it says. "
    "Never run a build, a test suite, a formatter or claude. "
    "Never touch any path outside this folder; relative paths only. "
    "Do not commit or push. "
    "The test bullets are test code you must write; "
    "a round that only describes its tests is failed. "
    "Write {report_rel} before you stop."
)

# Added when an earlier run of the same round already changed files.
AGAIN_PROMPT = (
    " An earlier run already did part of this in the same folder, so line numbers in the brief may have moved: "
    "compare each file with git diff HEAD first, keep what is right, "
    "and add or correct only what is missing or differs from the brief."
)

INVENTORY_PROMPT = (
    "Read {task_rel} and answer it in {report_rel}. "
    "Do not edit any other file. "
    "Cite every fact as path:line."
)


def _abs_workdir(workdir):
    workdir_s = str(workdir)
    if (
        not os.path.isabs(workdir_s)
        and not workdir_s.startswith("/")
        and not workdir_s.startswith("\\")
    ):
        return os.path.abspath(workdir_s)
    return workdir_s


def _values(tpl, *, workdir, prompt, model, effort, task_file, remote=False):
    model_s = tpl.model if model is None else str(model)
    effort_s = tpl.effort if effort is None else str(effort)
    if remote:
        if task_file is not None:
            raise AgentError("task file is not supported on a remote host")
        return {
            "model": model_s,
            "effort": effort_s,
            "workdir": str(workdir),
            "prompt": str(prompt),
            "task_file": "",
            "task_rel": "",
        }
    workdir_s = _abs_workdir(workdir)
    if task_file is None:
        task_file_s = ""
        task_rel_s = ""
    else:
        work_abs = os.path.abspath(workdir_s)
        file_abs = os.path.abspath(str(task_file))
        try:
            rel = os.path.relpath(file_abs, work_abs)
        except ValueError:
            raise AgentError("task file must be under workdir")
        if rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
            raise AgentError("task file must be under workdir")
        task_file_s = file_abs
        task_rel_s = rel.replace(os.sep, "/")
    return {
        "model": model_s,
        "effort": effort_s,
        "workdir": workdir_s,
        "prompt": str(prompt),
        "task_file": task_file_s,
        "task_rel": task_rel_s,
    }


def _render_element(name, element, values):
    for match in _PLACEHOLDER_RE.findall(element):
        key = match[1:-1]
        if key not in values:
            raise AgentError(
                "agent %s: unknown placeholder {%s}" % (name, key)
            )

    def _one(match):
        return values[match.group(0)[1:-1]]

    return _PLACEHOLDER_RE.sub(_one, element)


def render(
    tpl,
    form,
    *,
    workdir,
    prompt,
    model=None,
    effort=None,
    task_file=None,
    resolve_exe=True,
    env=None,
    remote=False,
) -> list[str]:
    """Render ``tpl`` in ``form`` to an argv list."""
    if form != "rw" and form != "ro":
        raise AgentError("form must be rw or ro")
    if not prompt:
        raise AgentError("empty prompt")
    argv_tpl = tpl.rw if form == "rw" else tpl.ro
    if argv_tpl is None:
        raise AgentError("agent %s has no read-only form" % tpl.name)
    values = _values(
        tpl,
        workdir=workdir,
        prompt=prompt,
        model=model,
        effort=effort,
        task_file=task_file,
        remote=remote,
    )
    out: list[str] = []
    for element in argv_tpl:
        rendered = _render_element(tpl.name, element, values)
        if _SINGLE_RE.match(element) is not None and rendered == "":
            if out and out[-1].startswith("-"):
                out.pop()
            continue
        out.append(rendered)
    if resolve_exe and out:
        exe0 = out[0]
        if (
            ("/" in exe0 or "\\" in exe0)
            and not os.path.isabs(exe0)
            and not exe0.startswith("/")
            and not exe0.startswith("\\")
            and not _DRIVE_RE.match(exe0)
        ):
            out[0] = os.path.join(_abs_workdir(workdir), exe0)
        path_val = None
        if env:
            if os.name == "nt":
                for _k, _v in env.items():
                    if str(_k).upper() == "PATH":
                        path_val = _v
                        break
            elif "PATH" in env:
                path_val = env["PATH"]
        if path_val is not None:
            found = shutil.which(out[0], path=path_val)
        else:
            found = shutil.which(out[0])
        if found is None:
            raise AgentError(
                "agent %s: %s not found on PATH" % (tpl.name, out[0])
            )
        out[0] = found
        lowered = found.lower()
        if lowered.endswith(".cmd") or lowered.endswith(".bat"):
            for element in out[1:]:
                if (
                    '"' in element
                    or "&" in element
                    or "|" in element
                    or "<" in element
                    or ">" in element
                    or "^" in element
                    or "%" in element
                    or "!" in element
                    or "\r" in element
                    or "\n" in element
                ):
                    raise AgentError(
                        "agent %s: argument holds a character cmd.exe"
                        " would parse; refusing to run a .cmd launcher"
                        " with it" % tpl.name
                    )
    return out


def render_env(tpl, *, workdir) -> dict[str, str]:
    """Render each env value with ``{workdir}`` only."""
    workdir_s = str(workdir)
    result: dict[str, str] = {}
    for key, value in tpl.env:
        for match in _PLACEHOLDER_RE.findall(value):
            inner = match[1:-1]
            if inner != "workdir":
                raise AgentError(
                    "agent %s: unknown placeholder {%s}" % (tpl.name, inner)
                )
        result[key] = value.replace("{workdir}", workdir_s)
    return result


def _check_prompt_path(value):
    text = str(value) if value is not None else ""
    if not text:
        raise AgentError("prompt paths must be relative to the worktree")
    if text[0] in "/\\":
        raise AgentError("prompt paths must be relative to the worktree")
    if os.path.isabs(text) or _DRIVE_RE.match(text):
        raise AgentError("prompt paths must be relative to the worktree")
    if ".." in re.split(r"[\\/]", text):
        raise AgentError("prompt paths must be relative to the worktree")


def implementer_prompt(brief_rel, report_rel) -> str:
    """Format the implementer prompt for worktree-relative paths."""
    _check_prompt_path(brief_rel)
    _check_prompt_path(report_rel)
    return IMPLEMENTER_PROMPT.format(
        brief_rel=brief_rel, report_rel=report_rel
    )


def inventory_prompt(task_rel, report_rel) -> str:
    """Format the inventory prompt for worktree-relative paths."""
    _check_prompt_path(task_rel)
    _check_prompt_path(report_rel)
    return INVENTORY_PROMPT.format(task_rel=task_rel, report_rel=report_rel)


def resolve(name, data) -> AgentTemplate:
    """Return the shipped template for ``name`` overridden by ``data``."""
    from .shipped import DEFAULT_FALLBACK_PATTERNS, SHIPPED

    agents = data.get("agents") if isinstance(data, dict) else None
    entry = None
    if isinstance(agents, dict):
        candidate = agents.get(name)
        if isinstance(candidate, dict):
            entry = candidate
    base = SHIPPED.get(name)
    if entry is None:
        if base is not None:
            return base
        raise AgentError("unknown agent %s" % name)
    if base is not None:
        rw = tuple(entry["rw"]) if "rw" in entry else base.rw
        ro = tuple(entry["ro"]) if "ro" in entry else base.ro
        if "env" in entry and isinstance(entry["env"], dict):
            env = tuple(entry["env"].items())
        else:
            env = base.env
        if "fallback_patterns" in entry:
            fallback = tuple(entry["fallback_patterns"])
        else:
            fallback = base.fallback_patterns
        host = entry.get("host")
        if host == "local":
            host = None
        return AgentTemplate(
            name=name,
            rw=rw,
            ro=ro,
            model=entry.get("model", base.model),
            effort=entry.get("effort", base.effort),
            env=env,
            status="experimental",
            fallback_patterns=fallback,
            timeout_s=entry.get("timeout_s", base.timeout_s),
            host=host,
        )
    env_map = entry.get("env", {})
    env = tuple(env_map.items()) if isinstance(env_map, dict) else ()
    host = entry.get("host")
    if host == "local":
        host = None
    return AgentTemplate(
        name=name,
        rw=tuple(entry.get("rw", ())),
        ro=tuple(entry["ro"]) if "ro" in entry else None,
        model=entry.get("model", ""),
        effort=entry.get("effort", ""),
        env=env,
        status="experimental",
        fallback_patterns=tuple(
            entry.get("fallback_patterns", DEFAULT_FALLBACK_PATTERNS)
        ),
        timeout_s=entry.get("timeout_s", 3600),
        host=host,
    )


def run_agent(
    root,
    tpl,
    form,
    *,
    workdir,
    prompt,
    model=None,
    effort=None,
    task_file=None,
    tag="agent",
    host=None,
) -> str:
    """Render ``tpl`` and start it as a job; return the job id."""
    if host is not None:
        if not host.ssh:
            raise AgentError("host %s has no ssh alias" % host.name)
        workdir_s = str(workdir)
        env = render_env(tpl, workdir=workdir_s)
        if env:
            raise AgentError(
                "agent %s sets env; not supported on host %s"
                % (tpl.name, host.name)
            )
        argv = render(
            tpl,
            form,
            workdir=workdir_s,
            prompt=prompt,
            model=model,
            effort=effort,
            task_file=task_file,
            resolve_exe=False,
            remote=True,
        )
        from .. import remote_git

        found, message = remote_git.which(host, argv[0])
        if not found:
            raise AgentError(message)
        host_os = "windows" if host.os == "windows" else "posix"
        return jobs.start(
            root, argv, cwd=workdir_s, tag=tag,
            host=host.ssh, host_os=host_os,
        )
    workdir_abs = _abs_workdir(workdir)
    env = render_env(tpl, workdir=workdir_abs)
    argv = render(
        tpl,
        form,
        workdir=workdir_abs,
        prompt=prompt,
        model=model,
        effort=effort,
        task_file=task_file,
        resolve_exe=True,
        env=env,
    )
    return jobs.start(root, argv, cwd=workdir_abs, tag=tag, env=env)


@dataclass(frozen=True)
class RunResult:
    job_id: str
    state: str
    rc: int | None
    elapsed_s: float
    timed_out: bool
    stopped_by: str | None = None
    detail: str = ""
    slept_s: float = 0.0


_SLEPT_S = 300.0  # a poll that comes this late means the machine was suspended
_LOST_S = 600.0  # a host job that cannot be read for this long is given up as LOST (BL-239)
_LOST_POLL_S = 15.0


def slept_note(res) -> str:
    """Say how long the machine was suspended while `res` ran; "" when it was not."""
    if not res.slept_s:
        return ""
    return "the machine was suspended for %d min while it ran" % max(1, round(res.slept_s / 60))


def run_and_wait(
    root,
    tpl,
    form,
    *,
    workdir,
    prompt,
    model=None,
    effort=None,
    task_file=None,
    tag="agent",
    timeout_s=None,
    poll_s=1.0,
    clock=time.monotonic,
    sleep=time.sleep,
    host=None,
    on_start=None,
    watch=None,
    watch_every_s=30.0,
) -> RunResult:
    """Render ``tpl``, start it and poll until it ends or ``timeout_s`` kills it. ``watch(job_id)``, when given, runs every ``watch_every_s`` seconds; a non-empty reason stops the job. Time the machine was suspended does not count; the result says it in ``slept_s``."""
    limit = tpl.timeout_s if timeout_s is None else timeout_s
    if limit <= 0:
        raise AgentError("timeout must be positive")
    t0 = clock()
    extra: dict = {}
    if host is not None:
        extra["host"] = host
    job_id = run_agent(
        root,
        tpl,
        form,
        workdir=workdir,
        prompt=prompt,
        model=model,
        effort=effort,
        task_file=task_file,
        tag=tag,
        **extra,
    )
    if on_start is not None:
        on_start(job_id)
    last_watch = last = t0
    slept = 0.0
    lost_at = None
    lost = ""
    while True:
        try:
            current = jobs.state(root, job_id)
        except jobs.JobError as exc:
            if host is None:
                raise
            current, lost = None, str(exc)
        now = clock()
        if now - last > poll_s + _SLEPT_S:
            # The machine was suspended: Windows counts that in the monotonic clock.
            slept += now - last - poll_s
            t0 += now - last - poll_s
            last_watch += now - last - poll_s
            if lost_at is not None:
                lost_at += now - last - poll_s
        last = now
        if current is not None and current.name != "RUNNING":
            return RunResult(
                job_id, current.name, current.rc, now - t0, False,
                detail=current.detail, slept_s=slept,
            )
        if current is None:
            # The job on the host goes on without the connection, so one failed read ends nothing.
            if lost_at is None:
                lost_at = now
            if now - lost_at >= _LOST_S or now - t0 >= limit:
                return RunResult(job_id, "LOST", None, now - t0, False, detail=lost)
            sleep(max(poll_s, _LOST_POLL_S))
            continue
        lost_at = None
        if now - t0 >= limit:
            try:
                jobs.stop(root, job_id)
            except jobs.JobError:
                return RunResult(job_id, "RUNNING", None, clock() - t0, True)
            fresh = jobs.state(root, job_id)
            return RunResult(
                job_id, fresh.name, fresh.rc, clock() - t0, True
            )
        if watch is not None and clock() - last_watch >= watch_every_s:
            last_watch = clock()
            reason = watch(job_id)
            if reason:
                try:
                    jobs.stop(root, job_id)
                except jobs.JobError:
                    return RunResult(job_id, "RUNNING", None, clock() - t0, False, reason)
                fresh = jobs.state(root, job_id)
                return RunResult(job_id, fresh.name, fresh.rc, clock() - t0, False, reason)
        sleep(poll_s)
