"""Run gate, verify and commit for an implemented round in one call (BL-61)."""

from __future__ import annotations

import os
import sys

from . import config, gate, gate_report, jobs, verify, commit
from .pipeline import rounds, state


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _gates_jobs_map(batch, member, n) -> dict:
    """Return the round's `gates` step jobs map (empty when missing)."""
    try:
        data = state.load(batch)
    except (state.StateError, OSError):
        return {}
    rnd = rounds.find_round(data, member, n)
    if not isinstance(rnd, dict):
        return {}
    steps = rnd.get("steps")
    if not isinstance(steps, dict):
        return {}
    gates_step = steps.get("gates")
    if not isinstance(gates_step, dict):
        return {}
    kept = gates_step.get("jobs")
    if not isinstance(kept, dict):
        return {}
    return dict(kept)


def _still_running(root, batch, member, n):
    """Return [(gate name, job id)] for gates whose job still runs."""
    found = []
    for name, job_id in sorted(_gates_jobs_map(batch, member, n).items()):
        if not isinstance(job_id, str) or not job_id:
            continue
        try:
            current = jobs.state(root, job_id)
        except (jobs.JobError, OSError):
            continue
        if current.name == "RUNNING":
            found.append((name, job_id))
    return found


def _print_still_running(root, batch, member, n) -> None:
    """Name gate jobs that are still running."""
    for name, job_id in _still_running(root, batch, member, n):
        print(
            "round: gate %s still running as job %s; wait with: pl wait %s, "
            "or stop it with: pl job stop %s"
            % (name, job_id, job_id, job_id)
        )


class _HostLost(Exception):
    """The host of a gate job gave no answer; the job may still run there."""


def _wait_state(root, job_id, poll_s):
    """Wait for `job_id` and return its state (`None` when unreadable)."""
    try:
        for _event in jobs.watch(
            root, job_id, poll_s=poll_s, silent_min=float("inf")
        ):
            if _event.kind == "LOST":
                raise _HostLost(_event.line)
    except (jobs.JobError, OSError):
        pass
    try:
        return jobs.state(root, job_id)
    except (jobs.JobError, OSError) as exc:
        if jobs.on_host(root, job_id):
            raise _HostLost("job %s: %s" % (job_id, exc))
        return None


def _read_output(root, job_id) -> str:
    """Return a gate job's output (`""` when unreadable)."""
    try:
        return jobs.output(root, job_id)
    except (jobs.JobError, OSError):
        return ""


def _print_report(found, text) -> None:
    """Print the short failure report for one gate's last attempt."""
    if found:
        for name, reason in found[:20]:
            if reason:
                print("  x %s: %s" % (name, reason))
            else:
                print("  x %s" % name)
        if len(found) > 20:
            print("  ... %d more" % (len(found) - 20))
        return
    if text:
        lines = [
            line for line in text.splitlines() if line.strip()
        ][-20:]
        for line in lines:
            print("  | %s" % line)


def run(root, batch_dir, message, member=None, round_n=None, poll_s=10.0,
        no_red=False, red_evidence=None, no_commit=False, push=False) -> int:
    """Gate, verify and commit one implemented round; return the exit code."""
    try:
        return _run(
            root, batch_dir, message, member, round_n, poll_s,
            no_red, red_evidence, no_commit, push,
        )
    except _HostLost as exc:
        print("round: %s" % exc)
        print(
            "round: run the same pl round again when the host answers; "
            "it takes up a gate that still runs or has passed"
        )
        print("round: stopped at gates (rc 2)")
        return 2


def _run(root, batch_dir, message, member, round_n, poll_s,
         no_red, red_evidence, no_commit, push):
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
    cr_found = verify.cr_precheck(loaded, _rnd)
    if cr_found:
        for path in cr_found:
            print("FAIL %s: added line ends with CR" % path)
        print("HINT %s" % verify.CR_HINT)
        print("round: stopped at line endings (rc 1)")
        return 1
    gates_cfg = cfg_entry.get("gates")
    if not isinstance(gates_cfg, dict):
        gates_cfg = {}
    serial = cfg_entry.get("gates_serial") is True
    declared = list(gates_cfg) if serial else sorted(gates_cfg)
    if not declared:
        print("round: gates none")
        if cfg_entry.get("head_test") is not True:
            print(
                "HINT nothing runs the new tests on the round's own code: "
                "set members.%s.gates, or members.%s.head_test = true" % (member, member)
            )
    else:
        try:
            taken = gate.take_up(root, batch, declared, member, n)
        except jobs.JobError as exc:
            raise _HostLost(str(exc))
        for name in sorted(taken):
            print(
                "round: gate %s taken up from the last run, job %s"
                % (name, taken[name])
            )
        rest = [name for name in declared if name not in taken]
        rc = 0
        if rest:
            rc = verify.precheck(
                root, batch, member=member, round_n=n, no_red=no_red,
                red_evidence=red_evidence, refuse_own=not no_commit,
            )
            if rc != 0:
                if rc == 1:
                    print("round: verify result in %s" % os.path.join(batch, "state.json"))
                _print_still_running(root, batch, member, n)
                print("round: stopped at verify before the gates (rc %d)" % rc)
                return rc
            for name in sorted(taken):
                _wait_state(root, taken[name], poll_s)
            if not serial:
                rc = gate.start(root, batch, rest, member=member, round_n=n)
        if rc != 0:
            _print_still_running(root, batch, member, n)
            print("round: stopped at gates (rc %d)" % rc)
            return rc
        jobs_map = _gates_jobs_map(batch, member, n)
        known_cfg = cfg_entry.get("known_failures", [])
        if not isinstance(known_cfg, list):
            known_cfg = []
        retry_cfg = cfg_entry.get("gate_retry", 0)
        if isinstance(retry_cfg, bool) or not isinstance(retry_cfg, int):
            retry_cfg = 0
        failures = 0
        not_run = []
        for name in declared:
            if serial and name in rest:
                if failures:
                    not_run.append(name)
                    continue
                rc = gate.start(root, batch, [name], member=member, round_n=n)
                if rc != 0:
                    waiting = [item for item in declared if item in rest]
                    print("round: gates not run: %s" % ", ".join(waiting[waiting.index(name):]))
                    _print_still_running(root, batch, member, n)
                    print("round: stopped at gates (rc %d)" % rc)
                    return rc
                jobs_map = _gates_jobs_map(batch, member, n)
            job_id = jobs_map.get(name)
            if not isinstance(job_id, str) or not job_id:
                print("round: gate %s DIED rc -" % name)
                failures += 1
                continue
            current = _wait_state(root, job_id, poll_s)
            if (
                current is not None
                and current.name == "DONE"
                and current.rc == 0
            ):
                continue
            text = _read_output(root, job_id)
            found = gate_report.failures(text)
            if (
                current is not None
                and current.name == "DONE"
                and current.rc != 0
                and gate_report.known_only(found, known_cfg)
            ):
                print(
                    "round: gate %s known failures only (%d)"
                    % (name, len(found))
                )
                continue
            used = 0
            settled = False
            last_current = current
            last_text = text
            last_found = found
            while used < retry_cfg:
                rc = gate.start(
                    root, batch, [name], member=member, round_n=n
                )
                if rc != 0:
                    break
                used += 1
                fresh_map = _gates_jobs_map(batch, member, n)
                new_id = fresh_map.get(name)
                if not isinstance(new_id, str) or not new_id:
                    break
                job_id = new_id
                current = _wait_state(root, job_id, poll_s)
                last_current = current
                if (
                    current is not None
                    and current.name == "DONE"
                    and current.rc == 0
                ):
                    print(
                        "round: gate %s flaky: passed on retry %d"
                        % (name, used)
                    )
                    settled = True
                    break
                last_text = _read_output(root, job_id)
                last_found = gate_report.failures(last_text)
                if (
                    current is not None
                    and current.name == "DONE"
                    and current.rc != 0
                    and gate_report.known_only(last_found, known_cfg)
                ):
                    print(
                        "round: gate %s known failures only (%d)"
                        % (name, len(last_found))
                    )
                    settled = True
                    break
            if settled:
                continue
            if last_current is None:
                kind = "DIED"
                rc_text = "-"
            else:
                kind = last_current.name
                rc_text = (
                    str(last_current.rc)
                    if last_current.rc is not None
                    else "-"
                )
            print("round: gate %s %s rc %s" % (name, kind, rc_text))
            _print_report(last_found, last_text)
            full = gate_report.disk_full(last_text)
            if full:
                print(
                    "HINT the output of gate %s says '%s': free space where it ran and run pl round again "
                    "before you read these failures as code errors" % (name, full)
                )
            failures += 1
        if not_run:
            print("round: gates not run: %s" % ", ".join(not_run))
        if failures:
            _print_still_running(root, batch, member, n)
            print("round: stopped at gates (rc 1)")
            return 1
        print("round: gates ok (%d gates)" % len(declared))
    rc = verify.run(
        root, batch, member=member, round_n=n, no_red=no_red,
        red_evidence=red_evidence, refuse_own=not no_commit,
    )
    print("round: verify result in %s" % os.path.join(batch, "state.json"))
    if rc != 0:
        print("round: stopped at verify (rc %d)" % rc)
        return rc
    if no_commit:
        print("round: commit skipped")
    else:
        rc = commit.run(root, batch, message, member=member, round_n=n, push=push)
        if rc != 0:
            if rc == commit.PUSH_FAILED:
                print("round: committed, but the push failed (rc %d)" % rc)
            else:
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
