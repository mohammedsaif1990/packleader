"""SSH transport to a POSIX host (BL-40).

The remote work dir is ``.packleader/jobs`` relative to the ssh login
dir. This module reuses ``remote_win.ssh_argv``, ``remote_win.fetch``
and ``remote_win._run``.
"""

from __future__ import annotations

import shlex

from packleader import remote_win
from packleader.jobs import JobError

_POSIX_NAMES = ("Linux", "Darwin", "FreeBSD", "OpenBSD", "NetBSD")


def run_sh(alias, text, host_dir=None, limit_s=None) -> str:
    """Run *text* with ``sh -s`` on the host, return its stdout."""
    if host_dir is None:
        d_line = 'd="$(pwd)/.packleader/jobs"\n'
    else:
        d_line = "d='%s'\n" % str(host_dir)
    full = d_line + text
    data = "\n".join(full.splitlines()) + "\n"
    argv = remote_win.ssh_argv() + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        alias,
        "sh -s",
    ]
    return remote_win._run(alias, argv, input=data, limit_s=limit_s).rstrip()


def start(alias, job_id, argv, cwd, host_dir=None) -> int:
    """Start a remote job body and return the remote pid (D3)."""
    for element in argv:
        for ch in element:
            if ch == "\x00" or ch == "\r" or ch == "\n":
                raise JobError(
                    "unsupported character in remote command: %s" % repr(ch)
                )
    if cwd is not None:
        for ch in str(cwd):
            if ch == "\x00" or ch == "\r" or ch == "\n":
                raise JobError(
                    "unsupported character in remote command: %s" % repr(ch)
                )
    quoted = " ".join(shlex.quote(a) for a in argv)
    if cwd is None:
        cd_line = 'cd "$HOME"'
    else:
        cd_line = "cd -- %s" % shlex.quote(str(cwd))
    body = "\n".join(
        [
            'here=$(cd "$(dirname "$0")" && pwd)',
            cd_line
            + ' || { echo "cannot cd" > "$here/%s.out"; echo 127 > "$here/%s.rc"; echo done > "$here/%s.done"; exit 127; }'
            % (job_id, job_id, job_id),
            quoted + ' > "$here/%s.out" 2>&1 </dev/null' % job_id,
            'echo $? > "$here/%s.rc"' % job_id,
            'echo done > "$here/%s.done"' % job_id,
        ]
    )
    script = "\n".join(
        [
            'mkdir -p "$d"',
            'cat > "$d/%s.sh" <<\'PL_BODY_END\'' % job_id,
            body,
            "PL_BODY_END",
            ': > "$d/%s.out"' % job_id,
            'if command -v setsid >/dev/null 2>&1; then setsid nohup sh "$d/%s.sh" </dev/null >/dev/null 2>&1 & else nohup sh "$d/%s.sh" </dev/null >/dev/null 2>&1 & fi'
            % (job_id, job_id),
            'echo "PID=$!"',
        ]
    )
    out = run_sh(alias, script, host_dir=host_dir)
    if out.startswith("PID="):
        try:
            return int(out[4:].strip())
        except ValueError:
            raise JobError("ssh %s: bad start reply" % alias)
    raise JobError("ssh %s: bad start reply" % alias)


# owner <pid> <job id>: prints the id when the process runs that job's script, `?` when it runs something else and
# nothing when its command line cannot be read.
_OWNER_SH = """owner() {
if [ -r "/proc/$1/cmdline" ]; then c=$(tr '\\000' ' ' < "/proc/$1/cmdline"); else c=$(ps -ww -o args= -p "$1"); fi 2>/dev/null
case "$c" in "") ;; *"/$2.sh"*) echo "$2" ;; *) echo "?" ;; esac
}"""


def state(alias, job_id, pid, host_dir=None):
    """Read the remote job state for *pid* (D4)."""
    from packleader.jobs import JobState

    script = "\n".join(
        [
            'if [ -f "$d/%s.done" ]; then isdone=1; else isdone=0; fi' % job_id,
            'rc="-"',
            'if [ -f "$d/%s.rc" ]; then t=$(cat "$d/%s.rc" 2>/dev/null); t=$(printf "%%s" "$t" | tr -d \' \\t\\r\\n\'); if [ -n "$t" ]; then rc="$t"; fi; fi'
            % (job_id, job_id),
            _OWNER_SH,
            "alive=0",
            "if kill -0 %d 2>/dev/null; then alive=1; fi" % pid,
            'if [ $alive -eq 1 ] && [ "$(owner %d %s)" = "?" ]; then alive=2; fi' % (pid, job_id),
            'echo "STATE $isdone $rc $alive"',
        ]
    )
    out = remote_win.ask(lambda: run_sh(alias, script, host_dir=host_dir))
    parts = out.split()
    if len(parts) != 4 or parts[0] != "STATE":
        raise JobError("ssh %s: bad state reply" % alias)
    _, done_s, rc_s, alive_s = parts
    if done_s not in ("0", "1") or alive_s not in ("0", "1", "2"):
        raise JobError("ssh %s: bad state reply" % alias)
    if done_s == "1":
        try:
            rc = int(rc_s)
        except (TypeError, ValueError):
            return JobState("DIED", None, "bad rc file")
        return JobState("DONE", rc, "")
    if alive_s == "1":
        return JobState("RUNNING", None, "")
    return JobState("DIED", None, "pid reused" if alive_s == "2" else "no process")


def states(alias, pairs, host_dir=None, limit_s=None) -> dict:
    """Read the state of each (job id, pid) of *pairs* with one call; return {job id: JobState}."""
    script = "\n".join(
        [
            _OWNER_SH,
            'live() { if kill -0 "$1" 2>/dev/null; then echo "LIVE $1 $(owner "$1" "$2")"; fi; }',
        ]
        + ["live %d %s" % (pid, job_id) for job_id, pid in pairs]
        + [
            'for f in "$d"/*.done; do',
            'if [ -f "$f" ]; then',
            'f="${f%.done}"; rc=""',
            'if [ -f "$f.rc" ]; then read -r rc < "$f.rc"; fi',
            'echo "DONE ${f##*/} ${rc:--}"',
            "fi",
            "done",
            "echo END",
        ]
    )
    return remote_win.read_states(alias, run_sh(alias, script, host_dir=host_dir, limit_s=limit_s), pairs)


def stop(alias, job_id, pid, host_dir=None) -> bool:
    """Kill the remote *pid* and wait up to 5 s for it to go (D5)."""
    script = "\n".join(
        [
            "tree=$( { ps -A -o pid= -o ppid= 2>/dev/null || ps -e -o pid= -o ppid= 2>/dev/null; } | awk -v root=%d '{p[$1]=$2} END{d[root]=1; do{c=0; for(k in p){if(!(k in d) && (p[k] in d)){d[k]=1;c=1}}}while(c); for(k in d) print k}' )" % pid,
            "kill -TERM -%d 2>/dev/null; kill -TERM %d $tree 2>/dev/null" % (pid, pid),
            "i=0",
            "while [ $i -lt 25 ]; do",
            "if ! kill -0 %d 2>/dev/null; then break; fi" % pid,
            "sleep 0.2",
            "i=$((i+1))",
            "done",
            "alive=0",
            "if kill -0 %d 2>/dev/null; then alive=1; fi" % pid,
            "for p in $tree; do if kill -0 $p 2>/dev/null; then alive=1; fi; done",
            "if [ $alive -eq 1 ]; then",
            "kill -KILL -%d 2>/dev/null; kill -KILL %d $tree 2>/dev/null" % (pid, pid),
            "fi",
            "if kill -0 %d 2>/dev/null; then echo \"ALIVE\"; else echo \"STOPPED\"; fi" % pid,
        ]
    )
    out = run_sh(alias, script, host_dir=host_dir).strip()
    if out == "STOPPED":
        return True
    if out == "ALIVE":
        raise JobError(
            "could not stop job %s on %s: pid %d still running"
            % (job_id, alias, pid)
        )
    raise JobError("ssh %s: bad stop reply" % alias)


def fetch_out(alias, job_id, local_path, host_dir=None) -> None:
    """Copy the remote ``<id>.out`` over *local_path* (D6)."""
    remote_win.fetch(alias, job_id + ".out", local_path, host_dir=host_dir, keep_time=True)


def probe(alias) -> str:
    """Return ``"posix"`` or ``"windows"`` for *alias* (D7)."""
    argv = remote_win.ssh_argv() + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        alias,
        "uname -s",
    ]
    try:
        out = remote_win._run(alias, argv)
    except JobError:
        return "windows"
    lines = out.splitlines()
    first = lines[0].strip() if lines else ""
    for prefix in _POSIX_NAMES:
        if first.startswith(prefix):
            return "posix"
    return "windows"
