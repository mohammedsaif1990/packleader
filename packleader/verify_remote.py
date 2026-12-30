"""Remote-worktree reads and red-on-base for `pl verify` (BL-75b2b)."""

from __future__ import annotations

import time

from . import jobs
from . import remote_git
from .jobs import JobError


class VerifyRemoteError(RuntimeError):
    pass


_DIFF_ARGS = (
    "-c", "core.autocrlf=false",
    "-c", "core.quotepath=false",
    "diff", "--no-color", "--no-ext-diff", "--no-renames",
)

HOST_LOST_S = 900


def collect(host, wt, base_sha):
    """Fingerprint the remote worktree and diff base against its tree.

    Return ``(tree, numstat_bytes, unified_bytes, None)``; on failure
    return ``(None, None, None, message)``.
    """
    tree, why = remote_git.tree_or_error(host, wt)
    if tree is None:
        return (
            None, None, None,
            "cannot fingerprint remote worktree %s: %s" % (wt, why),
        )
    numstat, numstat_err = remote_git.run_git(
        host, wt, *(_DIFF_ARGS + ("--numstat", base_sha, tree))
    )
    if numstat is None:
        return (None, None, None, numstat_err)
    unified, unified_err = remote_git.run_git(
        host, wt, *(_DIFF_ARGS + ("--unified=0", base_sha, tree))
    )
    if unified is None:
        return (None, None, None, unified_err)
    return (
        tree,
        numstat.encode("utf-8"),
        unified.encode("utf-8"),
        None,
    )


def read_rel(host, wt, tree, rel) -> bytes | None:
    """Return the bytes of repo-relative *rel* on the remote worktree."""
    if rel.startswith(".packleader/"):
        try:
            text = remote_git.cat(host, wt + "/" + rel, strict=True)
        except JobError as exc:
            raise VerifyRemoteError("%s could not be read on host %s: %s; run this again when the host answers" % (rel, host.name, exc))
        if text is None:
            return None
        return text.encode("utf-8")
    out, _err = remote_git.run_git(host, wt, "show", "%s:%s" % (tree, rel))
    if out is None:
        return None
    return out.encode("utf-8")


def _cleanup(host, wt, red) -> None:
    """Best-effort removal of the remote red-base worktree."""
    remote_git.unlink_dir(host, remote_git.join(red, "node_modules"))
    remote_git.run_git(host, wt, "worktree", "remove", "--force", red)
    remote_git.rmtree(host, red)
    remote_git.run_git(host, wt, "worktree", "prune")


def host_run(root, host, cwd, cmd, timeout_s, tag, clock=time.monotonic, sleep=time.sleep, poll_s=1.0):
    """Run *cmd* in *cwd* on the host and wait for it; return (rc, out, timed_out)."""
    from . import gate

    argv = gate._remote_argv(host, cmd)
    try:
        job_id = jobs.start(
            root, argv, cwd=cwd, tag=tag, host=host.ssh,
            host_os=(
                "windows" if host.os == "windows" else "posix"
            ),
        )
    except JobError as exc:
        raise VerifyRemoteError(str(exc))
    t0 = clock()
    lost = None
    while True:
        try:
            current = jobs.state(root, job_id)
            if current.name != "RUNNING":
                if current.name == "DIED" or current.rc is None:
                    raise VerifyRemoteError(
                        "host job died: %s" % current.detail
                    )
                return (
                    current.rc,
                    jobs.output(root, job_id).encode("utf-8"),
                    False,
                )
        except JobError as exc:
            now = clock()
            if lost is None:
                lost = now
            if now - lost >= HOST_LOST_S or now - t0 >= timeout_s:
                raise VerifyRemoteError("%s; job %s may still run on the host, run pl verify again when the host answers" % (exc, job_id))
            sleep(poll_s)
            continue
        if current.name == "RUNNING":
            lost = None
        if clock() - t0 >= timeout_s:
            try:
                text = jobs.output(root, job_id)
            except JobError:
                text = ""
            try:
                jobs.stop(root, job_id)
            except JobError:
                pass
            return (None, (text or "").encode("utf-8"), True)
        sleep(poll_s)


def red_run(root, host, wt, base_sha, n, tree, new_tests, cmd, timeout_s,
            clock=time.monotonic, sleep=time.sleep, poll_s=1.0):
    """Run *cmd* on a remote base checkout; return (rc, out, timed_out)."""
    norm = str(wt).replace("\\", "/").rstrip("/")
    parent, _, last = norm.rpartition("/")
    if not parent:
        parent = "/"
    red = remote_git.join(parent, ".redbase-%s-r%d" % (last, n))
    _cleanup(host, wt, red)
    try:
        added, add_err = remote_git.run_git(
            host, wt, "worktree", "add", "--detach", red, base_sha
        )
        if added is None:
            raise VerifyRemoteError(add_err)
        remote_git.link_dir(host, remote_git.join(wt, "node_modules"), remote_git.join(red, "node_modules"))
        checked, check_err = remote_git.run_git(
            host, red, "checkout", tree, "--", *new_tests
        )
        if checked is None:
            raise VerifyRemoteError(check_err)
        return host_run(root, host, red, cmd, timeout_s, "verify-red", clock, sleep, poll_s)
    finally:
        _cleanup(host, wt, red)
