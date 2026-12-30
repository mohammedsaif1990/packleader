"""Remote git over ssh for a member on a remote host (BL-75a)."""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import time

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


# PowerShell reads and writes text in the console's code page, where most letters outside English become "?".
_UTF8 = "try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}\n"


def _remote(host, text):
    """Run *text* on *host*; the only place reaching the runners."""
    if host.os == "windows":
        from . import remote_win

        return remote_win.run_ps(host.ssh, _UTF8 + text)
    from . import remote_posix

    return remote_posix.run_sh(host.ssh, text)


def _ask(host, text):
    """Run *text* on *host*; for a text that may run twice."""
    from . import remote_win

    return remote_win.ask(lambda: _remote(host, text))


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
        body = "\n".join(lines[:-1]).strip()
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


_REPEATABLE = frozenset(("cat-file", "diff", "fetch", "log", "ls-files", "ls-tree", "merge-base", "remote", "rev-list", "rev-parse", "show", "status"))


def _repeatable(args):
    i = 0
    while i + 1 < len(args) and args[i] == "-c":
        i += 2
    if i >= len(args):
        return False
    if args[i] in _REPEATABLE:
        return True
    if args[i] == "worktree" and i + 1 < len(args) and args[i + 1] == "list":
        return True
    return False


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
        if _repeatable(str_args):
            out = _ask(host, text)
        else:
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
        out = _ask(host, text)
    except JobError as exc:
        return (False, str(exc))
    first, _message = _split(out, "which %s" % name)
    if first is None:
        return (False, "agent CLI %s not found on host %s" % (name, host.name))
    return (True, "")


def busy_process(host, patterns) -> tuple:
    """Check whether a listed busy pattern matches a host process."""
    if host.os == "windows":
        quoted = ", ".join(_ps_quote(p) for p in patterns)
        text = (
            "$p = @(%s); "
            "$hit = Get-CimInstance Win32_Process | Where-Object { "
            "$c = $_.CommandLine; $c -and "
            "@($p | Where-Object { "
            "$c.IndexOf($_, [StringComparison]::OrdinalIgnoreCase) -ge 0 "
            "}).Count } | Select-Object -First 1; "
            "if ($hit) { "
            "Write-Output (\"BUSY \" + $hit.ProcessId + \" \" + $hit.CommandLine) "
            "}; "
            "Write-Output \"__PL_RC=0\""
        ) % quoted
    else:
        lines = ["out=$(ps -eo pid=,args=)", "hit=\"\"", "for _ in 1; do"]
        for pattern in patterns:
            lines.append(
                "hit=$(printf '%%s\\n' \"$out\" | grep -F -i -- %s | head -n 1)"
                % shlex.quote(str(pattern))
            )
            lines.append("if [ -n \"$hit\" ]; then echo \"BUSY $hit\"; break; fi")
        lines.append("done")
        lines.append("echo \"__PL_RC=0\"")
        text = "\n".join(lines)
    try:
        out = _ask(host, text)
    except JobError as exc:
        return (None, str(exc))
    body, message = _split(out, "busy check")
    if body is None:
        return (None, message)
    for line in body.splitlines():
        if line.startswith("BUSY "):
            return (line[len("BUSY "):].strip()[:80], "")
    return (None, "")


_HEX40_RE = re.compile(r"[0-9a-fA-F]{40}\Z")


def tree_or_error(host, wt):
    """Return ``(tree, "")`` or ``(None, reason)`` for the remote worktree."""
    text_wt = str(wt)
    if host.os == "windows":
        repo_q = _ps_quote(text_wt)
        text = (
            "$idx = Join-Path $env:TEMP "
            "(\"pl-fp-\" + [Guid]::NewGuid().ToString() + \".idx\"); "
            "$env:GIT_INDEX_FILE = $idx; "
            "try { "
            "& git -C %s read-tree HEAD 2>&1; "
            "if ($LASTEXITCODE -eq 0) "
            "{ & git -C %s -c core.autocrlf=false add -A 2>&1; } "
            "if ($LASTEXITCODE -eq 0) "
            "{ & git -C %s write-tree 2>&1; } "
            "Write-Output \"__PL_RC=$LASTEXITCODE\" "
            "} finally "
            "{ Remove-Item -Force $idx -ErrorAction SilentlyContinue }"
        ) % (repo_q, repo_q, repo_q)
    else:
        repo_q = shlex.quote(text_wt)
        text = (
            "IDX=$(mktemp -u); export GIT_INDEX_FILE=\"$IDX\"; "
            "git -C %s read-tree HEAD 2>&1; RC=$?; "
            "if [ $RC -eq 0 ]; then "
            "git -C %s -c core.autocrlf=false add -A 2>&1; RC=$?; fi; "
            "if [ $RC -eq 0 ]; then "
            "git -C %s write-tree 2>&1; RC=$?; fi; "
            "rm -f \"$IDX\"; echo \"__PL_RC=$RC\""
        ) % (repo_q, repo_q, repo_q)
    try:
        out = _ask(host, text)
    except JobError as exc:
        return (None, str(exc))
    body, message = _split(out, "fingerprint")
    if body is None:
        return (None, message)
    lines = body.splitlines()
    if not lines:
        return (None, "no tree id in the answer")
    candidate = lines[-1].strip()
    if not _HEX40_RE.match(candidate):
        return (None, "no tree id in the answer")
    return (candidate, "")


def tree_fingerprint(host, wt) -> str | None:
    """Return the git tree id of the remote worktree's working state.

    Computed without touching the working tree or the real index by
    using a temporary ``GIT_INDEX_FILE``. Returns ``None`` when the
    fingerprint is unreadable (not a repo, unborn HEAD, host failure).
    """
    return tree_or_error(host, wt)[0]


def mkdir(host, path):
    """Create *path* on *host* (parents included)."""
    text_path = str(path)
    if "\x00" in text_path or "\r" in text_path or "\n" in text_path:
        raise ValueError("git argument must not contain NUL, CR or LF")
    if host.os == "windows":
        text = (
            "New-Item -ItemType Directory -Force -Path %s 2>&1\n"
            "if ($?) { Write-Output \"__PL_RC=0\" } "
            "else { Write-Output \"__PL_RC=1\" }"
        ) % _ps_quote(text_path)
    else:
        text = "mkdir -p %s 2>&1\necho \"__PL_RC=$?\"" % shlex.quote(text_path)
    try:
        out = _ask(host, text)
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
        text = (
            "Set-Content -NoNewline -Path %s -Value '*' 2>&1\n"
            "if ($?) { Write-Output \"__PL_RC=0\" } "
            "else { Write-Output \"__PL_RC=1\" }"
        ) % _ps_quote(ignore)
    else:
        text = "printf '*\\n' > %s 2>&1\necho \"__PL_RC=$?\"" % shlex.quote(ignore)
    try:
        out = _ask(host, text)
    except JobError as exc:
        return (None, str(exc))
    return _split(out, "write .gitignore")


UPLOAD_RETRY_WAIT_S = 5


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
        first = err_text or ("scp exited %d" % code)
        print(
            "NOTE scp to %s failed (%s); trying once more in %s s"
            % (host.ssh, first, UPLOAD_RETRY_WAIT_S),
            file=sys.stderr,
        )
        time.sleep(UPLOAD_RETRY_WAIT_S)
        code, err_text = _scp(argv)
        if code != 0:
            return err_text or ("scp exited %d" % code)
        return None
    return None


def cat(host, path, strict=False) -> str | None:
    """Return the text of *path* on *host*; None when unreadable.

    With *strict* a host that gives no answer raises JobError instead.
    """
    text_path = str(path)
    if host.os == "windows":
        text = (
            "Get-Content -Raw -Encoding UTF8 -LiteralPath %s 2>&1\n"
            "if ($?) { Write-Output \"__PL_RC=0\" } "
            "else { Write-Output \"__PL_RC=1\" }"
        ) % _ps_quote(text_path)
    else:
        text = "cat %s 2>/dev/null\necho \"__PL_RC=$?\"" % shlex.quote(
            text_path
        )
    try:
        out = _ask(host, text)
    except JobError:
        if strict:
            raise
        return None
    body, _message = _split(out, "cat %s" % text_path)
    if body is None or body == "":
        return None
    return body


def link_dir(host, src, dest) -> bool:
    """Best-effort link of directory src at dest on host; True when dest is a link afterwards."""
    for text_arg in (str(src), str(dest)):
        if "\x00" in text_arg or "\r" in text_arg or "\n" in text_arg:
            raise ValueError("git argument must not contain NUL, CR or LF")
    if host.os == "windows":
        S = _ps_quote(str(src).replace("/", "\\"))
        D = _ps_quote(str(dest).replace("/", "\\"))
        text = (
            "if ((Test-Path -LiteralPath %s -PathType Container) "
            "-and -not (Test-Path -LiteralPath %s)) "
            "{ cmd /c mklink /J %s %s | Out-Null }\n"
            "if (Test-Path -LiteralPath %s) "
            "{ Write-Output \"__PL_RC=0\" } "
            "else { Write-Output \"__PL_RC=1\" }"
        ) % (S, D, D, S, D)
    else:
        S = shlex.quote(str(src))
        D = shlex.quote(str(dest))
        text = (
            "if [ -d %s ] && [ ! -e %s ] && [ ! -L %s ]; "
            "then ln -s %s %s >/dev/null 2>&1; fi\n"
            "if [ -L %s ]; "
            "then echo \"__PL_RC=0\"; else echo \"__PL_RC=1\"; fi"
        ) % (S, D, D, S, D, D)
    try:
        out = _ask(host, text)
    except JobError:
        return False
    body, _message = _split(out, "link %s" % dest)
    return body is not None


def unlink_dir(host, path) -> None:
    """Best-effort removal of the link at path on host; a real directory is never touched."""
    text_path = str(path)
    if "\x00" in text_path or "\r" in text_path or "\n" in text_path:
        raise ValueError("git argument must not contain NUL, CR or LF")
    if host.os == "windows":
        P = _ps_quote(text_path.replace("/", "\\"))
        text = (
            "$plI = Get-Item -LiteralPath %s -Force "
            "-ErrorAction SilentlyContinue\n"
            "if ($plI -and ($plI.Attributes "
            "-band [IO.FileAttributes]::ReparsePoint)) "
            "{ [IO.Directory]::Delete(%s) }"
        ) % (P, P)
    else:
        P = shlex.quote(text_path)
        text = "if [ -L %s ]; then rm -f %s; fi" % (P, P)
    try:
        _ask(host, text)
    except JobError:
        pass
    return None


def rmtree(host, path) -> None:
    """Best-effort removal of *path* on *host*; errors are ignored."""
    text_path = str(path)
    if host.os == "windows":
        text = (
            "Remove-Item -Recurse -Force -LiteralPath %s "
            "-ErrorAction SilentlyContinue"
        ) % _ps_quote(text_path)
    else:
        text = "rm -rf %s" % shlex.quote(text_path)
    try:
        _ask(host, text)
    except JobError:
        pass
    return None


_WIN_CR_PS = (
    "$plT = [IO.Path]::GetTempFileName()\n"
    "& git -C %(repo)s -c core.autocrlf=false -c core.quotepath=false diff --no-color --no-ext-diff --no-renames -U0 \"--output=$plT\" %(base)s %(tree)s 2>$null\n"
    "$plRc = $LASTEXITCODE\n"
    "$plHit = @{}\n"
    "if ($plRc -eq 0) {\n"
    "    $plF = ''\n"
    "    foreach ($plL in ([IO.File]::ReadAllText($plT) -split \"`n\")) {\n"
    "        if ($plL.StartsWith('+++ ')) { $plF = $plL.Substring(6) }\n"
    "        elseif ($plL.StartsWith('+') -and $plL.EndsWith(\"`r\") -and $plF) { $plHit[$plF] = 1 }\n"
    "    }\n"
    "}\n"
    "Remove-Item -LiteralPath $plT -Force -ErrorAction SilentlyContinue\n"
    "foreach ($plP in $plHit.Keys) {\n"
    "    & git -C %(repo)s grep -q -e \"`r\" %(base)s -- \":(literal)$plP\" 2>$null\n"
    "    if ($LASTEXITCODE -ne 0) { Write-Output $plP }\n"
    "}\n"
    "Write-Output \"__PL_RC=$plRc\"\n"
)


def cr_paths(host, wt, base_sha, tree) -> list[str] | None:
    """Return sorted paths with CR-added lines; None when the check failed."""
    if host.os == "windows":
        _check_args(str(wt), [str(base_sha), str(tree)])
        text = _WIN_CR_PS % {
            "repo": _ps_quote(str(wt)),
            "base": _ps_quote(str(base_sha)),
            "tree": _ps_quote(str(tree)),
        }
    else:
        str_args = [
            "-c", "core.autocrlf=false",
            "-c", "core.quotepath=false",
            "diff", "--no-color", "--no-ext-diff", "--no-renames",
            "--unified=0", str(base_sha), str(tree),
        ]
        _check_args(str(wt), str_args)
        repo_q = shlex.quote(str(wt))
        args_q = " ".join(shlex.quote(a) for a in str_args)
        awk = "/^\\+\\+\\+ /{f=substr($0,7)} /^\\+.*\\r$/{print f}"
        base_q = shlex.quote(str(base_sha))
        text = "git -C %s %s 2>&1 | awk '%s' | sort -u | while IFS= read -r f; do git -C %s cat-file blob %s:\"$f\" 2>/dev/null | grep -q \"$(printf '\\r')\" || printf '%%s\\n' \"$f\"; done\necho \"__PL_RC=$?\"" % (
            repo_q,
            args_q,
            awk,
            repo_q,
            base_q,
        )
    try:
        out = _ask(host, text)
    except JobError:
        return None
    body, _message = _split(out, "git diff --unified=0")
    if body is None:
        return None
    return sorted({line.strip() for line in body.splitlines() if line.strip()})
