"""Remote git over ssh for a member on a remote host (BL-75a)."""

from __future__ import annotations

import shlex
import subprocess

from .jobs import JobError


def _ps_quote(text):
    """Single-quote *text* for PowerShell (``'`` doubled)."""
    return "'" + str(text).replace("'", "''") + "'"


def is_abs(path):
    """Return True when *path* is absolute on its host."""
    if not isinstance(path, str) or not path:
        return False
    if path.startswith("/"):
        return True
    if (
        len(path) >= 3
        and path[0].isalpha()
        and path[1] == ":"
        and path[2] in "/\\"
    ):
        return True
    return False


def join(parent, *parts):
    """Join remote path parts with ``/``."""
    base = str(parent).replace("\\", "/").rstrip("/")
    for part in parts:
        piece = str(part).replace("\\", "/").strip("/")
        if piece:
            if base:
                base = base + "/" + piece
            else:
                base = piece
    return base


def _remote(host, text):
    """Run *text* on *host*; the only place reaching the runners."""
    if host.os == "windows":
        from . import remote_win

        return remote_win.run_ps(host.ssh, text)
    from . import remote_posix

    return remote_posix.run_sh(host.ssh, text)


def _split(out, what):
    """Split the ``__PL_RC=<n>`` marker off *out*."""
    lines = out.splitlines()
    if not lines:
        return (None, "%s exited ?" % what)
    last = lines[-1].strip()
    if not last.startswith("__PL_RC="):
        body = out.strip()
        return (None, body or ("%s exited ?" % what))
    try:
        num = int(last[len("__PL_RC="):].strip())
    except ValueError:
        body = out.strip()
        return (None, body or ("%s exited ?" % what))
    body = ("\n".join(lines[:-1])).strip()
    if num == 0:
        return (body, "")
    return (None, body or ("%s exited %d" % (what, num)))


def _check_args(repo, args):
    for item in (repo,) + tuple(args):
        text = str(item)
        if "\x00" in text or "\r" in text or "\n" in text:
            raise ValueError("git argument must not contain NUL, CR or LF")


def run_git(host, repo, *args):
    """Run ``git -C <repo> <args>`` on *host*."""
    _check_args(str(repo), [str(a) for a in args])
    str_args = [str(a) for a in args]
    if host.os == "windows":
        repo_q = _ps_quote(str(repo))
        args_q = " ".join(_ps_quote(a) for a in str_args)
        text = "& git -C %s %s 2>&1\nWrite-Output \"__PL_RC=$LASTEXITCODE\"" % (
            repo_q,
            args_q,
        )
    else:
        repo_q = shlex.quote(str(repo))
        args_q = " ".join(shlex.quote(a) for a in str_args)
        text = "git -C %s %s 2>&1\necho \"__PL_RC=$?\"" % (repo_q, args_q)
    try:
        out = _remote(host, text)
    except JobError as exc:
        return (None, str(exc))
    return _split(out, "git %s" % " ".join(str_args))


def which(host, exe):
    """Check *exe* is on the PATH of *host*."""
    name = str(exe)
    if host.os == "windows":
        text = "if (Get-Command %s -ErrorAction SilentlyContinue) { Write-Output \"__PL_RC=0\" } else { Write-Output \"__PL_RC=1\" }" % _ps_quote(
            name
        )
    else:
        text = "command -v %s >/dev/null 2>&1\necho \"__PL_RC=$?\"" % shlex.quote(
            name
        )
    try:
        out = _remote(host, text)
    except JobError as exc:
        return (False, str(exc))
    first, _message = _split(out, "which %s" % name)
    if first is None:
        return (False, "agent CLI %s not found on host %s" % (name, host.name))
    return (True, "")


def mkdir(host, path):
    """Create *path* on *host* (parents included)."""
    text_path = str(path)
    if "\x00" in text_path or "\r" in text_path or "\n" in text_path:
        raise ValueError("git argument must not contain NUL, CR or LF")
    if host.os == "windows":
        text = "New-Item -ItemType Directory -Force -Path %s 2>&1\nWrite-Output \"__PL_RC=$LASTEXITCODE\"" % _ps_quote(
            text_path
        )
    else:
        text = "mkdir -p %s 2>&1\necho \"__PL_RC=$?\"" % shlex.quote(text_path)
    try:
        out = _remote(host, text)
    except JobError as exc:
        return (None, str(exc))
    return _split(out, "mkdir %s" % text_path)


def write_ignore(host, wt):
    """Write ``*`` to ``<wt>/.packleader/run/.gitignore`` on *host*."""
    wt_text = str(wt)
    ignore = join(wt_text, ".packleader/run/.gitignore")
    if "\x00" in ignore or "\r" in ignore or "\n" in ignore:
        raise ValueError("git argument must not contain NUL, CR or LF")
    if host.os == "windows":
        text = "Set-Content -NoNewline -Path %s -Value '*' 2>&1\nWrite-Output \"__PL_RC=$LASTEXITCODE\"" % _ps_quote(
            ignore
        )
    else:
        text = "printf '*\\n' > %s 2>&1\necho \"__PL_RC=$?\"" % shlex.quote(ignore)
    try:
        out = _remote(host, text)
    except JobError as exc:
        return (None, str(exc))
    return _split(out, "write .gitignore")


def _scp(argv):
    """Run scp; return ``(returncode, stderr stripped)``."""
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return (1, str(exc))
    return (proc.returncode, (proc.stderr or "").strip())


def upload(host, local_file, remote_path):
    """Copy *local_file* to *remote_path* on *host*."""
    parent = str(remote_path).replace("\\", "/")
    if "/" in parent:
        parent = parent.rsplit("/", 1)[0]
    else:
        parent = "."
    made, made_err = mkdir(host, parent)
    if made is None:
        return made_err
    from . import remote_win

    argv = remote_win.scp_argv() + [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        str(local_file),
        "%s:%s" % (host.ssh, str(remote_path)),
    ]
    code, err_text = _scp(argv)
    if code != 0:
        return err_text or ("scp exited %d" % code)
    return None
