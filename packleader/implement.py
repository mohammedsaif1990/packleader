"""Run the implementer role detached on a put round, with fallback (B5a-4)."""

from __future__ import annotations

import os
import sys

from . import config, install_check, jobs, put, remote_git, verify
from .agents import canary, fallback, template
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


LEFT_MAX = 8
NEW_MAX = 4


def _git_out(workdir, host, *args):
    """Return git's output for the round's worktree, or `None` on any error."""
    try:
        if host is not None:
            out, _ = remote_git.run_git(host, workdir, *args)
        else:
            out, _ = put._git(workdir, *args)
    except (ValueError, OSError):
        return None
    return out


def _left_lines(workdir, host, batch, member, n):
    """Return the lines that tell what a failed try left in the worktree."""
    retry = (
        "run the same round again with: pl implement %s --member %s --round %s"
        % (batch, member, n)
    )
    out = _git_out(workdir, host, "diff", "--numstat", "--no-renames", "HEAD")
    if out is None:
        return [
            "could not list the files this try changed in %s" % workdir,
            retry,
        ]
    rows = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        removed = int(parts[1]) if parts[1].isdigit() else 0
        rows.append((-removed, parts[2], parts[0], parts[1]))
    rows.sort()
    new_out = _git_out(
        workdir, host, "ls-files", "--others", "--exclude-standard"
    )
    new = [line for line in (new_out or "").splitlines() if line.strip()]
    if not rows and not new:
        return ["this try left no changed files in %s" % workdir, retry]
    lines = [
        "this try left %d changed and %d new files in %s:"
        % (len(rows), len(new), workdir)
    ]
    for _, path, added, removed in rows[:LEFT_MAX]:
        lines.append("  +%s -%s %s" % (added, removed, path))
    if len(rows) > LEFT_MAX:
        lines.append("  and %d more changed files" % (len(rows) - LEFT_MAX))
    for path in new[:NEW_MAX]:
        lines.append("  new %s" % path)
    if len(new) > NEW_MAX:
        lines.append("  and %d more new files" % (len(new) - NEW_MAX))
    lines.append(
        "a file may be cut short: check each one; put one back with "
        "git checkout -- <file> in that worktree"
    )
    lines.append(retry)
    return lines


def _changed_paths(workdir, host, ref="HEAD"):
    """Return the paths a try changed (tracked changes against `ref` and
    new files), leaving out .packleader/ and .radarhound/, or None when
    git cannot list them.
    """
    out = _git_out(workdir, host, "diff", "--numstat", "--no-renames", ref)
    new_out = _git_out(
        workdir, host, "ls-files", "--others", "--exclude-standard"
    )
    if out is None or new_out is None:
        return None
    seen = set()
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        seen.add(parts[2])
    for line in new_out.splitlines():
        if not line.strip():
            continue
        seen.add(line)
    return sorted(
        path
        for path in seen
        if not path.startswith(".packleader/")
        and not path.startswith(".radarhound/")
    )


def _report_text(workdir, host, report_rel):
    """Return the implementer report text, or `None` when there is none."""
    if host is not None:
        text = remote_git.cat(host, remote_git.join(workdir, report_rel))
    else:
        try:
            with open(os.path.join(workdir, *report_rel.split("/")), "rb") as handle:
                text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            return None
    if text is None or not text.strip():
        return None
    return text


def _compile_problems(workdir, base):
    """List the round's changed Python files that do not compile.

    The names come from `git diff --name-only base` (added or changed
    files, committed or not) plus `git ls-files --others` (new files),
    kept to `.py` names, deduplicated and sorted. Each problem is a
    `name:line: message` string. Return `None` when the files could
    not be listed. Never write a file.
    """
    changed = _git_out(
        workdir, None, "-c", "core.quotepath=off", "diff",
        "--name-only", "--no-renames", "--diff-filter=AM", base,
    )
    untracked = _git_out(
        workdir, None, "-c", "core.quotepath=off", "ls-files",
        "--others", "--exclude-standard",
    )
    if changed is None or untracked is None:
        return None
    names = []
    seen = set()
    for line in changed.splitlines() + untracked.splitlines():
        if not line.strip():
            continue
        if not line.endswith(".py"):
            continue
        if line in seen:
            continue
        seen.add(line)
        names.append(line)
    names.sort()
    problems = []
    for name in names:
        try:
            with open(os.path.join(workdir, name), "rb") as handle:
                source = handle.read()
        except OSError:
            continue
        try:
            compile(source, name, "exec", dont_inherit=True)
        except SyntaxError as exc:
            problems.append("%s:%s: %s" % (name, exc.lineno or 0, exc.msg))
        except ValueError as exc:
            problems.append("%s:0: %s" % (name, exc))
    return problems


# Windows runs these wrong without CRLF, so they are never rewritten.
_KEEP_CRLF = (".bat", ".cmd")


def _to_lf(loaded, rnd):
    """Rewrite with LF the files `pl round` would stop at for their CRLF.

    Those are the changed text files that git would store with CRLF while
    the base commit has none; `[verify] eol = "off"` and a round on a host
    give none. Print one line that names the files.
    """
    done = []
    for path in verify.cr_precheck(loaded, rnd):
        if path.lower().endswith(_KEEP_CRLF):
            continue
        full = os.path.join(rnd["worktree"], *path.split("/"))
        try:
            with open(full, "rb") as handle:
                content = handle.read()
            fixed = content.replace(b"\r\n", b"\n")
            if fixed == content:
                continue
            with open(full, "wb") as handle:
                handle.write(fixed)
        except OSError as exc:
            print("line endings: could not rewrite %s: %s" % (path, exc))
            continue
        done.append(path)
    if done:
        names = ", ".join(done[:LEFT_MAX])
        if len(done) > LEFT_MAX:
            names += " and %d more" % (len(done) - LEFT_MAX)
        print("line endings: CRLF rewritten with LF in %s" % names)


# The name older callers and tests use.
_ended_try = rounds.ended_try


def _live_job(root, earlier):
    """The job of the failed try that is still running, or may be; else None (BL-239)."""
    attempts = earlier.get("attempts") if isinstance(earlier, dict) else None
    last = attempts[-1] if isinstance(attempts, list) and attempts else None
    if not isinstance(last, dict) or not last.get("job"):
        return None
    job = last["job"]
    try:
        return job if jobs.state(root, job).name == "RUNNING" else None
    except (jobs.JobError, OSError) as exc:
        # A job that cannot be read is not known to have ended.
        return None if str(exc).startswith("unknown job") else job


def _live_error(member, n, job) -> None:
    _error(
        "round %s of %s: job %s of the failed try may still be running; wait for it (pl wait %s) "
        "or stop it (pl job stop %s), then run this again; with its host gone for good, put the brief "
        "again for a new round" % (n, member, job, job, job)
    )


def start(root, batch_dir, member=None, round_n=None, again=False) -> int:
    """Start a detached implementer run on a put round; return exit code.

    `again` runs a step that is DONE once more on the same worktree and brief (BL-265).
    """
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    try:
        agents = fallback.chain(loaded.data, "implementer")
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
    earlier = None
    if "implement" in steps:
        earlier = steps["implement"]
        ended = rounds.ended_try(root, earlier)
        if ended is not None:
            earlier = dict(earlier, outcome="FAILED", detail=ended)
        outcome = earlier.get("outcome") if isinstance(earlier, dict) else None
        if outcome != "FAILED" and not (again and outcome == "DONE"):
            text = "round %s of %s was already implemented; put the brief again for a new round" % (n, member)
            if outcome == "DONE" and "commit" not in steps:
                text += ", or let the implementer add what it left out here: pl implement %s --member %s --round %s --again" % (
                    batch, member, n)
            _error(text)
            return 2
        if "commit" in steps:
            _error(
                "round %s of %s is already committed; "
                "put the brief again for a new round" % (n, member)
            )
            return 2
        live = _live_job(root, earlier)
        if live is not None:
            _live_error(member, n, live)
            return 2
    root_abs = os.path.abspath(str(root))
    batch_abs = os.path.abspath(batch)
    pl_path = None
    if install_check.status() == "release":
        pl_path = install_check.launcher()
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
    old_steps = None
    if earlier is not None:
        old_steps = dict(steps)
        tries = earlier.get("earlier_tries")
        if not isinstance(tries, list):
            tries = []
        tries = tries + [
            {
                key: value
                for key, value in earlier.items()
                if key != "earlier_tries"
            }
        ]
        try:
            steps.pop("verify", None)
            steps.pop("gates", None)
            state.set_step(
                data, member, n, "implement",
                outcome="RUNNING", earlier_tries=tries,
            )
            state.save(batch, data)
        except (state.StateError, OSError) as exc:
            _error(exc)
            return 2
    try:
        job_id = jobs.start(root, argv, cwd=root_abs, tag="implement")
    except (jobs.JobError, OSError) as exc:
        if old_steps is not None:
            rnd["steps"] = old_steps
            try:
                state.save(batch, data)
            except OSError as save_exc:
                _error(save_exc)
            _error(exc)
            return 2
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
    note = None if rnd.get("host") else canary.shell_note(agents[0][0])
    if note is not None:
        print(note)
    if earlier is not None:
        print(
            "retry: the earlier try (job %s) ended %s: %s"
            % (earlier.get("job"), earlier.get("outcome"), earlier.get("detail"))
        )
        print(
            "this run starts from the worktree as it is now, "
            "with whatever that try left changed"
        )
    return 0


def accept(root, batch_dir, member=None, round_n=None) -> int:
    """Mark a FAILED or missing implement step DONE once its report and
    changed files are there; return the exit code.
    """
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
    outside = "implement" not in steps
    current = steps.get("implement")
    if not isinstance(current, dict):
        current = {}
    ended = rounds.ended_try(root, current)
    if ended is not None:
        current = dict(current, outcome="FAILED", detail=ended)
    outcome = "FAILED" if outside else current.get("outcome")
    if outcome == "RUNNING":
        _error(
            "round %s of %s: the implement step is still RUNNING (job %s); "
            "wait for it to end" % (n, member, current.get("job"))
        )
        return 2
    if outcome == "DONE":
        # A round script may accept every round; on a good one there is nothing to say sorry for (BL-240).
        print(
            "round %s of %s: the implement step is already DONE; "
            "nothing to accept" % (n, member)
        )
        return 0
    if outcome != "FAILED":
        _error(
            "round %s of %s: the implement step is %s, not FAILED; "
            "nothing to accept" % (n, member, outcome)
        )
        return 2
    live = _live_job(root, current)
    if live is not None:
        _live_error(member, n, live)
        return 2
    host_name = rnd.get("host")
    if host_name:
        host, host_code = _round_host(root, member, n, host_name)
        if host_code != 0:
            return 2
    else:
        host = None
    workdir = rnd.get("worktree") or root
    report_rel = ".packleader/run/report_%s_r%s.md" % (member, n)
    if _report_text(workdir, host, report_rel) is None:
        advice = "write the report there first, or run pl implement"
        if not outside:
            advice += " again to retry it"
        _error(
            "round %s of %s: no implementer report at %s in %s; %s"
            % (n, member, report_rel, workdir, advice)
        )
        return 2
    changed = _changed_paths(workdir, host)
    if changed is None:
        _error("could not list the files changed in %s" % workdir)
        return 2
    if not changed:
        _error(
            "round %s of %s: %s has no changed files besides the report; "
            "nothing to accept" % (n, member, workdir)
        )
        return 2
    if host is None:
        base = rnd.get("base_sha")
        if not isinstance(base, str) or not base:
            base = "HEAD"
        problems = _compile_problems(workdir, base)
        if problems is None:
            _error(
                "compile check: could not list the changed files in %s"
                % workdir
            )
            return 2
        if problems:
            _error(
                "round %s of %s: %d changed Python file(s) do not compile; "
                "fix them first" % (n, member, len(problems))
            )
            for line in problems:
                print(line, file=sys.stderr)
            return 2
        _to_lf(config.load(root), rnd)
    stored = steps.get("implement")
    if isinstance(stored, dict):
        fields = {
            key: value for key, value in stored.items() if key != "at"
        }
    else:
        fields = {}
    if outside:
        detail = "accepted: done outside pl implement"
        was = "the work was done outside pl implement"
    else:
        detail_text = current.get("detail") or "no detail"
        detail = "accepted after FAILED: %s" % detail_text
        was = "it was FAILED: %s" % detail_text
    fields.update(outcome="DONE", accepted=True, detail=detail)
    try:
        state.set_step(data, member, n, "implement", **fields)
        state.save(batch, data)
        state.write_tracker(batch, data)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    print(
        "accepted round %s of %s: the implement step is DONE "
        "(%s)" % (n, member, was)
    )
    print("kept %d changed files in %s" % (len(changed), workdir))
    print("next: pl round %s -m \"<message>\"" % batch)
    return 0


def _round_host(root, member, n, host_name):
    """Return (host entry, 0) for a remote round, or (None, 2) after
    printing why.
    """
    from . import worktree

    found_host, host_code = worktree.host_of(root, member)
    if host_code != 0:
        return (None, 2)
    if found_host is None:
        _error(
            "round %s of %s was put for host %s, but the member is local"
            % (n, member, host_name)
        )
        return (None, 2)
    if found_host.name != host_name:
        _error(
            "round %s of %s was put for host %s, but the member is on %s"
            % (n, member, host_name, found_host.name)
        )
        return (None, 2)
    return (found_host, 0)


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
        found_host, host_code = _round_host(root, member, n, host_name)
        if host_code != 0:
            return 2
        host_kw["host"] = found_host
    workdir = rnd.get("worktree") or root
    report_before = _report_text(workdir, host_kw.get("host"), report_rel)
    base = rnd.get("base_sha")
    if not isinstance(base, str) or not base:
        base = "HEAD"

    def _new_report():
        text = _report_text(workdir, host_kw.get("host"), report_rel)
        return text is not None and text != report_before

    def _finished():
        """The implementer writes its report last: a new one and changed files are finished work."""
        return _new_report() and bool(_changed_paths(workdir, host_kw.get("host"), base))

    try:
        prompt = template.implementer_prompt(brief_rel, report_rel)
        current = steps.get("implement")
        if isinstance(current, dict) and current.get("earlier_tries"):
            prompt += template.AGAIN_PROMPT
        res = fallback.run_role(
            root, loaded.data, "implementer", "rw",
            workdir=workdir, prompt=prompt, tag="implementer",
            finished=_finished, **host_kw,
        )
    except (template.AgentError, jobs.JobError, OSError) as exc:
        _record(batch, member, n, "FAILED", None, None, str(exc), [])
        print("FAILED %s" % exc)
        for line in _left_lines(workdir, host_kw.get("host"), batch, member, n):
            print(line)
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
    report_written = False
    if res.outcome != "DONE":
        if _new_report():
            report_written = True
            res = fallback.RoleResult(
                res.outcome, res.agent, res.model,
                res.detail + "; report written", res.attempts,
            )
    elif _changed_paths(workdir, host_kw.get("host"), base) == []:
        res = fallback.RoleResult(
            "FAILED", res.agent, res.model,
            "the run ended without a changed file (%s)" % res.detail, res.attempts,
        )
        if _new_report():
            print("its report may say why: %s" % report_rel)
    if res.outcome == "DONE" and "host" not in host_kw:
        _to_lf(loaded, rnd)
        problems = _compile_problems(workdir, base)
        if problems is None:
            print(
                "compile check: could not list the changed files in %s"
                % workdir
            )
        elif problems:
            res = fallback.RoleResult(
                "FAILED", res.agent, res.model,
                "compile check: %d changed Python file(s) do not compile"
                % len(problems),
                res.attempts,
            )
            for line in problems:
                print(line)
    stored = _record(
        batch, member, n, res.outcome, res.agent, res.model,
        res.detail, attempts,
    )
    print("%s %s" % (res.outcome, res.detail))
    if report_written:
        print(
            "the implementer wrote its report %s before the job ended: "
            "the work may be complete; read the report and check the "
            "files below before you run the round again" % report_rel
        )
        print(
            "if the work is complete, keep it with: pl implement %s "
            "--member %s --round %s --accept" % (batch, member, n)
        )
    if res.outcome != "DONE":
        for line in _left_lines(workdir, host_kw.get("host"), batch, member, n):
            print(line)
    if not stored:
        return 1
    return 0 if res.outcome == "DONE" else 1
