"""Static checks over one implement round (`pl verify`, B5b-2)."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from . import config, fingerprint, gate_report
from . import remote_git
from . import verify_given
from . import verify_remote
from . import verify_tests
from .judge import gate as _judge_gate
from .pipeline import rounds, state


_DEFAULT_TEST_GLOBS = (
    "tests/**",
    "test/**",
    "**/test_*.py",
    "**/*_test.*",
    "**/*Test.*",
    "**/*.test.*",
    "**/*.spec.*",
)

_TEST_NAME_RE = re.compile(r"(?<![\w/\]])test_[A-Za-z0-9_]+(?![\w.])")
_SCOPE_CITE_RE = re.compile(r"(?:([\w./-]+\.\w+)\s*)?:(\d+)(?:-(\d+))?")
_PATTERN_RE = re.compile(r"`([^`\s:]*\*[^`\s:]*)`")
_DOC_ENDS = (".md", ".rst", ".txt")
_NO_TEST_RE = re.compile(
    r"\s*(?:[-*]\s+)?No test\s*:?\s*Do\b((?:\s|,|and\b|Do\b|\d+\w?\b)+)"
)
_HUNK_RE = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+")
CR_HINT = (
    "added lines end with CR: write these files again with LF line ends "
    "(for example: sed -i 's/\\r$//' FILE); "
    "a file that needs CRLF gets a line like \"*.bat text eol=crlf\" "
    'in .gitattributes; eol = "off" under [verify] in '
    ".packleader/product.toml turns this check off"
)
_SCOPE_SLACK = 3
_SCOPE_REMOVED_FLOOR = 10
_SCOPE_SHOWN = 5
_SCOPE_FILES_MAX = 10

_RED_TIMEOUT_S = config.RED_TIMEOUT_S_DEFAULT
_KILL_WAIT_S = 10


def _quote_test_arg(path):
    """Quote one repo-relative test path for the platform shell."""
    if os.name == "nt":
        if " " in path or any(
            char in path for char in "&|<>^()%!"
        ):
            return '"%s"' % path
        return path
    return shlex.quote(path)


def _test_name(path):
    return path.rsplit("/", 1)[-1].split(".", 1)[0]


def _test_classes(paths):
    """Quoted `*Class*` filters for repo-relative test `paths`."""
    seen = set()
    result = []
    for path in paths:
        name = _test_name(path)
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(_quote_test_arg("*%s*" % name))
    return result


def _expand_test_cmd(test_cmd, paths):
    """Expand `{tests}`, `{test_classes}` and `{test_classes:FLAG}`; None when no class name."""
    classes = _test_classes(paths)
    if "{test_classes" in test_cmd and not classes:
        return None
    quoted_paths = " ".join(_quote_test_arg(path) for path in paths)

    def repl(match):
        if match.group(0) == "{tests}":
            return quoted_paths
        flag = match.group(1)
        return " ".join("%s %s" % (flag, name) if flag else name for name in classes)

    return config.TEST_CMD_RE.sub(repl, test_cmd)


def _link_deps(wt_path, red_path):
    """Link wt_path's node_modules into red_path; return True when the link was made."""
    src = os.path.join(str(wt_path), "node_modules")
    dest = os.path.join(str(red_path), "node_modules")
    if not os.path.isdir(src):
        return False
    if os.path.lexists(dest):
        return False
    try:
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", dest, src], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            return os.path.isjunction(dest)
        else:
            os.symlink(src, dest, target_is_directory=True)
            return True
    except (OSError, subprocess.SubprocessError):
        return False


def _clear_redbase(worktree, red_path):
    """Best-effort removal of the temp base worktree."""
    if not os.path.lexists(red_path):
        return
    link = os.path.join(red_path, "node_modules")
    if os.path.islink(link):
        try:
            os.unlink(link)
        except OSError:
            pass
    elif os.path.isjunction(link):
        try:
            os.rmdir(link)
        except OSError:
            pass
    _git_bytes(worktree, "worktree", "remove", "--force", red_path)
    shutil.rmtree(red_path, ignore_errors=True)
    _git_bytes(worktree, "worktree", "prune")


def _kill_tree_posix(pid):
    """Kill a red-command process group (POSIX)."""
    try:
        os.killpg(pid, getattr(signal, "SIGKILL", 9))
    except OSError:
        pass


def _kill_tree_nt(pid):
    """Kill a red-command process tree (Windows)."""
    extra = {}
    flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if flag:
        extra["creationflags"] = flag
    try:
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **extra,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _kill_tree(proc):
    """Kill the whole tree of a timed-out red command."""
    if os.name == "nt":
        _kill_tree_nt(proc.pid)
    else:
        _kill_tree_posix(proc.pid)
    try:
        proc.kill()
    except OSError:
        pass


def _run_red(cmd, cwd, timeout_s):
    """Run the red-on-base command; return (returncode, output, timed_out)."""
    extra = {}
    if os.name != "nt":
        extra["start_new_session"] = True
    proc = subprocess.Popen(
        cmd, shell=True, cwd=cwd,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        **extra,
    )
    try:
        try:
            out, _ = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            _kill_tree(proc)
            try:
                out, _ = proc.communicate(timeout=_KILL_WAIT_S)
            except subprocess.TimeoutExpired as exc2:
                out = exc2.stdout or exc.stdout or b""
            return (None, out or b"", True)
        return (proc.returncode, out or b"", False)
    finally:
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except OSError:
            pass


_MISSING_PKG_RE = re.compile(r"Cannot find package '([^']+)' imported from")
_MISSING_MODULE_RE = re.compile(r"Cannot find module '(?![A-Za-z]:)([^'./\\][^']*)'")


def _missing_package(out):
    """Return the package a Node test run could not load, or None."""
    text = (out if out is not None else b"").decode("utf-8", errors="replace")
    match = _MISSING_PKG_RE.search(text)
    if match is not None:
        return match.group(1)
    match = _MISSING_MODULE_RE.search(text)
    if match is not None:
        return match.group(1)
    return None


_ECHO_PREFIXES = ("+ ", "> ", "$ ")
_RESULT_RE = re.compile(
    r"^\s*(?:FAIL\b|not ok\b)"
    r"|\b[1-9]\d* (?:tests? )?(?:failed|FAILED|failures?)\b"
    r"|\b\w+Error\b|\bERR_[A-Z_]+"
    r"|^\d+:\d\d(?: [+~]\d+)* -[1-9]\d*: ",
    re.MULTILINE,
)


_COMPILE_RE = re.compile(
    r"^e: |: error: |\berror (?:TS|CS)\d+|\berror\[E\d+\]|\bcould not compile\b"
    r"|\bCompilation (?:error|failed)\b|\bCOMPILATION ERROR\b|:compile\w+ FAILED\b|\[build failed\]",
    re.MULTILINE,
)


def _says_no_compile(bullet_text):
    """True when the "Red on base:" clause of a test bullet says that the base does not compile."""
    return "compil" in " ".join(bullet_text.split()).lower().partition("red on base:")[2]


def _names_test(text, name):
    return re.search(
        r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])",
        text,
    ) is not None


def _red_shown(text, new_tests, no_compile=False):
    lines = [
        line for line in text.splitlines()
        if not line.lstrip().startswith(_ECHO_PREFIXES)
    ]
    rest = "\n".join(lines)
    if _RESULT_RE.search(rest) is not None or (no_compile and _COMPILE_RE.search(rest)):
        return True
    for path in new_tests:
        name = _test_name(path)
        if not name:
            continue
        if _names_test(rest, name):
            return True
    return False


def _keep_red(batch_dir, member, n, out, red_on_base, hints):
    """Save the whole output of a red run that showed no failed test, and name the file."""
    if not red_on_base.get("not_shown"):
        return
    path = Path(batch_dir) / ("red_%s_r%s.out" % (member, n))
    try:
        path.write_bytes(out or b"")
    except OSError:
        return
    hints.append("the red run's whole output is in %s" % path)


def _red_result(rc, out, timed_out, timeout_s, busy_rc, new_tests, no_compile=False):
    text = (out or b"").decode("utf-8", errors="replace")
    tail = ["  | %s" % line for line in text.splitlines()[-20:]]
    if timed_out:
        return (
            "red-on-base timed out after %s s, waiting for a busy host included; "
            "pl config set verify.red_timeout_s SECONDS changes the limit" % timeout_s,
            {"rc": None, "ok": False},
            tail,
        )
    if rc == 0:
        return (
            "new tests pass on base (red-on-base rc 0)",
            {"rc": 0, "ok": False},
            tail,
        )
    pkg = _missing_package(out)
    if pkg is not None:
        return (
            "red-on-base could not run: package '%s' is not "
            "installed where the base tests ran; run the new "
            "tests on the base where it is installed and pass "
            "--red-evidence FILE" % pkg,
            {"rc": rc, "ok": False},
            tail,
        )
    if busy_rc is not None and rc == busy_rc:
        return (
            "red-on-base not run: test_cmd exited %d, the member's busy_rc; "
            "run pl verify again when the host is free" % rc,
            {"rc": rc, "ok": False, "busy": True},
            tail,
        )
    if not _red_shown(text, new_tests, no_compile):
        return (
            "red-on-base not shown: test_cmd exited %s, but its output shows "
            "no failed test and names no new test file; if it could not run, "
            "run pl verify again; if the new tests do fail on the base, pass "
            "that output with --red-evidence FILE" % (rc,),
            {"rc": rc, "ok": False, "not_shown": True, "disk_full": gate_report.disk_full(text)},
            tail,
        )
    return (None, {"rc": rc, "ok": True, "disk_full": gate_report.disk_full(text)}, [])


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _git_bytes(repo, *args):
    """Run git in bytes mode; return (stdout, "") or (None, message)."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **extra,
        )
    except OSError as exc:
        return (None, str(exc))
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        if not err:
            err = "git %s exited %d" % (" ".join(args), proc.returncode)
        return (None, err)
    return (proc.stdout or b"", "")


def _matches_globs(path, globs):
    """True when `path` matches one glob, with the `**/` fallback."""
    for glob in globs:
        if fnmatch.fnmatchcase(path, glob):
            return True
        if glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]):
            return True
    return False


def _decode_path(raw):
    return raw.decode("utf-8", errors="replace")


def _names_in_files(grep_out):
    """Return the names in the output of `git grep -o COMMIT`, documents left out."""
    found = set()
    for line in grep_out.splitlines():
        path, _, name = line.partition(":")[2].rpartition(":")
        if not path.lower().endswith(_DOC_ENDS):
            found.add(name)
    return found


def _scope_cites(text):
    """Return `(file, first, last)` for every file:line cite in `text`."""
    found = []
    current = None
    for match in _SCOPE_CITE_RE.finditer(text):
        if match.group(1) is not None:
            current = match.group(1)
            while current.startswith("./"):
                current = current[2:]
        if current is None:
            continue
        first = int(match.group(2))
        last = first if match.group(3) is None else int(match.group(3))
        if last < first:
            first, last = last, first
        found.append((current, first, last))
    return found


def _scope_named(text, path):
    """Tell whether `text` names `path`, or a tail of it, as a whole word."""
    parts = path.split("/")
    for index in range(len(parts)):
        tail = "/".join(parts[index:])
        if re.search(r"(?<![\w./-])%s(?![\w/-])" % re.escape(tail), text):
            return True
    return any(re.search(rule, path) for rule in _scope_patterns(text))


def _evidence_files(brief_text, new_tests):
    """Return the files of `new_tests` that the red evidence must name.

    A file is left out when the test bullets do not name it and every Do step
    that names it has a "No test: Do N" line. When that leaves no file, all count.
    """
    lines = brief_text.splitlines()
    done = _judge_gate._section(lines, _judge_gate.DO_HEAD)
    if done is None:
        return new_tests
    steps = {}
    num = None
    for line in lines[done[0] + 1:done[1]]:
        hit = _judge_gate.STEP_RE.match(line)
        if hit:
            num = hit.group(1)
        if num is not None and not _NO_TEST_RE.match(line):
            steps.setdefault(num, []).append(line)
    waived = set()
    for line in lines:
        hit = _NO_TEST_RE.match(_judge_gate.spread_do(line))
        if hit:
            waived.update(re.findall(r"\b\d+\b", hit.group(1)))
    bullets = "\n".join(text for _, text in _judge_gate._bullets(lines))
    needed = []
    for path in new_tests:
        named = {
            num for num, body in steps.items()
            if _scope_named("\n".join(body), path)
        }
        if not named or named - waived or _scope_named(bullets, path):
            needed.append(path)
    return needed or new_tests


def _scope_patterns(text):
    """Return a regex for every file pattern that `text` holds as a code span.

    `*` stays in one folder and `**` crosses folders. A pattern without a dot
    or a folder, such as `test_*`, and one that says only a file type, such as
    `*.json` or `**/*.py`, names no file.
    """
    rules = []
    for pattern in sorted(set(_PATTERN_RE.findall(text))):
        folder, _, name = pattern.rpartition("/")
        if not re.search(r"[./]", pattern) or not re.search(
            r"\w", folder + name.split(".")[0]
        ):
            continue
        rule = "".join(
            {"**/": r"(?:.*/)?", "**": r".*", "*": r"[^/]*"}.get(part, re.escape(part))
            for part in re.split(r"(\*\*/|\*\*|\*)", pattern)
        )
        rules.append(r"(?:^|/)%s$" % rule)
    return rules


def _scope_cited_lines(ranges):
    """Count the distinct lines that `ranges` cover."""
    total = 0
    end = 0
    for first, last in sorted(ranges):
        first = max(first, end + 1)
        if last >= first:
            total += last - first + 1
            end = last
    return total


def _scope_flags(brief_text, changed, hunks):
    """Return the flags for changes that the brief does not name or cite."""
    text = brief_text.replace("\\", "/")
    cites = _scope_cites(text)
    if not cites:
        return []
    flags = []
    unnamed = 0
    for path in sorted(changed):
        entry = changed[path]
        if not _scope_named(text, path):
            unnamed += 1
            if unnamed <= _SCOPE_FILES_MAX:
                flags.append(
                    "%s: changed, but the brief does not name this file" % path
                )
            continue
        if entry["binary"]:
            continue
        ranges = [
            (first, last) for name, first, last in cites
            if path == name or path.endswith("/" + name)
        ]
        spots = hunks.get(path, [])
        if ranges:
            away = []
            for start, count in spots:
                end = start + count - 1 if count else start + 1
                if not any(
                    start <= last + _SCOPE_SLACK
                    and end >= first - _SCOPE_SLACK
                    for first, last in ranges
                ):
                    away.append(start)
            if away:
                shown = ", ".join(str(item) for item in away[:_SCOPE_SHOWN])
                if len(away) > _SCOPE_SHOWN:
                    shown += " and %d more" % (len(away) - _SCOPE_SHOWN)
                flags.append(
                    "%s: %d of %d changes are away from the lines the brief "
                    "cites (at line %s)" % (path, len(away), len(spots), shown)
                )
        cited = _scope_cited_lines(ranges)
        removed = entry["removed"]
        if removed > _SCOPE_REMOVED_FLOOR and removed > 2 * cited:
            flags.append(
                "%s: removes %d lines; the brief cites %d lines of this file"
                % (path, removed, cited)
            )
    if unnamed > _SCOPE_FILES_MAX:
        flags.append(
            "scope: %d more changed files that the brief does not name"
            % (unnamed - _SCOPE_FILES_MAX)
        )
    return flags


def _parse_changed(numstat_out, unified_out):
    """Split the two git outputs into `(changed, hunks)`."""
    changed = {}
    for raw in numstat_out.split(b"\n"):
        if not raw:
            continue
        parts = raw.split(b"\t")
        if len(parts) < 3:
            continue
        added_raw, removed_raw = parts[0], parts[1]
        path = _decode_path(b"\t".join(parts[2:]))
        if not path:
            continue
        if added_raw == b"-" or removed_raw == b"-":
            changed[path] = {
                "binary": True, "added": 0, "removed": 0, "added_lines": [],
            }
            continue
        try:
            added = int(added_raw)
            removed = int(removed_raw)
        except ValueError:
            continue
        changed[path] = {
            "binary": False, "added": added, "removed": removed,
            "added_lines": [],
        }
    hunks = {}
    current = None
    pending_old = None
    in_hunk = False
    for raw in unified_out.split(b"\n"):
        if raw.startswith(b"diff --git "):
            current = None
            pending_old = None
            in_hunk = False
        elif raw.startswith(b"--- ") and current is None and not in_hunk:
            old = raw[len(b"--- "):]
            if old.startswith(b"a/"):
                old = old[len(b"a/"):]
            pending_old = _decode_path(old)
        elif raw.startswith(b"+++ ") and current is None and not in_hunk:
            new = raw[len(b"+++ "):]
            if new == b"/dev/null":
                current = pending_old
            else:
                if new.startswith(b"b/"):
                    new = new[len(b"b/"):]
                current = _decode_path(new)
        elif raw.startswith(b"@@") and current is not None:
            in_hunk = True
            hunk = _HUNK_RE.match(raw)
            if hunk is not None and pending_old != "/dev/null":
                hunks.setdefault(current, []).append(
                    (int(hunk.group(1)), int(hunk.group(2) or 1))
                )
        elif raw.startswith(b"Binary files "):
            in_hunk = False
        elif in_hunk and current is not None and raw.startswith(b"+"):
            entry = changed.get(current)
            if entry is not None and not entry["binary"]:
                entry["added_lines"].append(raw[1:])
    return (changed, hunks)


def _local_diff(worktree, base_sha):
    """Diff the base commit against what a commit would store now.

    Return `(numstat, unified, "")` in bytes, or `(None, None, message)`.
    """
    stored, err = fingerprint.stored_tree(worktree)
    if stored is None:
        return (None, None, err)
    diff_args = [
        "-c", "core.quotepath=false",
        "diff", "--no-color", "--no-ext-diff", "--no-renames",
    ]
    numstat, err = _git_bytes(
        worktree, *(diff_args + ["--numstat", base_sha, stored])
    )
    if numstat is None:
        return (None, None, err)
    unified, err = _git_bytes(
        worktree, *(diff_args + ["--unified=0", base_sha, stored])
    )
    if unified is None:
        return (None, None, err)
    return (numstat, unified, "")


def _cr_fail_paths(changed, worktree, base_sha):
    """Return sorted paths with a CR-added line and no CRLF in the base."""
    found = []
    for path in sorted(changed):
        entry = changed[path]
        if entry["binary"]:
            continue
        if not any(line.endswith(b"\r") for line in entry["added_lines"]):
            continue
        out, _err = _git_bytes(
            worktree, "cat-file", "blob", "%s:%s" % (base_sha, path)
        )
        if out is None:
            found.append(path)
        elif b"\r\n" not in out:
            found.append(path)
    return found


def _base_moved(host, worktree, base_sha) -> tuple:
    """Return (how, HEAD, text): how and text as `rebase.head_moved` gives them."""
    from . import rebase

    def git(*args):
        if host is None:
            return _git_bytes(worktree, *args)
        out, err = remote_git.run_git(host, worktree, *args)
        return (None if out is None else out.encode("utf-8"), err)

    head, _err = git("rev-parse", "HEAD")
    found = (head or b"").decode("ascii", "replace").strip()
    how, text = rebase.head_moved(git, base_sha, found) if found else ("", "")
    return (how, found, text)


def cr_precheck(loaded, rnd):
    """Return paths that would fail the CR check, without running gates."""
    if not isinstance(rnd, dict):
        return []
    if rnd.get("host"):
        return []
    worktree = rnd.get("worktree")
    if not isinstance(worktree, str) or not os.path.isdir(worktree):
        return []
    base_sha = rnd.get("base_sha")
    if not isinstance(base_sha, str) or not base_sha:
        return []
    verify_cfg = loaded.data.get("verify")
    if not isinstance(verify_cfg, dict):
        verify_cfg = {}
    eol = verify_cfg.get("eol", "lf")
    if eol not in ("lf", "off"):
        eol = "lf"
    if eol != "lf":
        return []
    numstat_out, unified_out, _err = _local_diff(worktree, base_sha)
    if numstat_out is None:
        return []
    changed, _hunks = _parse_changed(numstat_out, unified_out)
    return _cr_fail_paths(changed, worktree, base_sha)


def _recorded_evidence(steps, tree):
    """The evidence file the round's last verify accepted, while it and the worktree are unchanged."""
    step = steps.get("verify")
    if not tree or not isinstance(step, dict) or step.get("tree") != tree:
        return None
    red = step.get("red_on_base")
    if not isinstance(red, dict) or red.get("ok") is not True:
        return None
    path = red.get("evidence")
    if not isinstance(path, str):
        return None
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    return path if hashlib.sha256(data).hexdigest() == red.get("sha256") else None


def run(root, batch_dir, member=None, round_n=None, no_red=False, red_evidence=None, refuse_own=False) -> int:
    """Check the round diff for report/test and line-ending rules.

    `refuse_own` ends a round that `pl commit` would refuse for commits made in its worktree (BL-274).
    """
    return _check(root, batch_dir, member, round_n, no_red, red_evidence, False, refuse_own)


def precheck(root, batch_dir, member=None, round_n=None, no_red=False, red_evidence=None, refuse_own=False) -> int:
    """Run the checks of `run` that need no test run; speak and record only on a fail."""
    return _check(root, batch_dir, member, round_n, no_red, red_evidence, True, refuse_own)


def _head_run(root, host, worktree, cmd, timeout_s, busy_rc):
    """Run the round's new tests on its own code; return (failure or None, exit code, last lines)."""
    try:
        if host is not None:
            rc, out, timed_out = verify_remote.host_run(root, host, worktree, cmd, timeout_s, "verify-head")
        else:
            rc, out, timed_out = _run_red(cmd, worktree, timeout_s)
    except verify_remote.VerifyRemoteError as exc:
        return ("new tests on the round's code: %s" % exc, None, [])
    if not timed_out and rc == 0:
        return (None, rc, [])
    tail = ["  | %s" % line for line in (out or b"").decode("utf-8", errors="replace").splitlines()[-20:]]
    if timed_out:
        why = "timed out after %s s (verify.red_timeout_s)" % timeout_s
    elif rc == busy_rc:
        why = "test_cmd could not run (rc %s, busy_rc)" % rc
    else:
        why = "test_cmd exited %s" % rc
    return ("new tests on the round's code: %s" % why, None if timed_out else rc, tail)


def _check(root, batch_dir, member, round_n, no_red, red_evidence, early, refuse_own) -> int:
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
        member, n, rnd = rounds.resolve(data, batch, member, round_n)
    except rounds.RoundError as exc:
        _error(exc)
        return 2
    steps = rnd.get("steps")
    if not isinstance(steps, dict):
        steps = {}
    refusal = rounds.implement_refusal(steps, n, member, root)
    if refusal is not None:
        _error(refusal)
        return 2
    worktree = rnd.get("worktree")
    host_name = rnd.get("host")
    host = None
    if not host_name:
        if not isinstance(worktree, str) or not os.path.isdir(worktree):
            _error(
                "worktree %s for round %s of %s is not a directory"
                % (worktree, n, member)
            )
            return 2
    else:
        from . import worktree as _wt

        host, code = _wt.host_of(root, member)
        if code != 0:
            return 2
        if host is None:
            _error(
                "round %s of %s was put for host %s, but the member is local"
                % (n, member, host_name)
            )
            return 2
        if host.name != host_name:
            _error(
                "round %s of %s was put for host %s, but the member is on %s"
                % (n, member, host_name, host.name)
            )
            return 2
        if not isinstance(worktree, str) or not worktree:
            _error(
                "worktree %s for round %s of %s is not set"
                % (worktree, n, member)
            )
            return 2
    base_sha = rnd.get("base_sha")
    if not isinstance(base_sha, str) or not base_sha:
        _error("round %s of %s has no base commit" % (n, member))
        return 2
    if "commit" not in steps:
        from . import rebase

        how, head, own = _base_moved(host, worktree, base_sha)
        if how == "own" and refuse_own:
            _error(
                "the worktree of round %s of %s holds commits that pl commit did not make, and pl commit "
                "refuses such a round: %s; then run pl round again" % (n, member, own)
            )
            return 2
        if how in rebase.MOVED:
            _error(
                "the worktree of round %s of %s was moved %s; run %s, then this again"
                % (n, member, rebase.MOVED[how], rebase.command(batch, member, n, head if how == "off" else None))
            )
            return 2
    members_cfg = loaded.data.get("members")
    cfg_entry = {}
    if isinstance(members_cfg, dict):
        entry = members_cfg.get(member)
        if isinstance(entry, dict):
            cfg_entry = entry
    test_globs = cfg_entry.get("test_globs")
    if (
        not isinstance(test_globs, list)
        or not test_globs
        or any(not isinstance(item, str) or not item for item in test_globs)
    ):
        test_globs = list(_DEFAULT_TEST_GLOBS)
    verify_cfg = loaded.data.get("verify")
    if not isinstance(verify_cfg, dict):
        verify_cfg = {}
    eol = verify_cfg.get("eol", "lf")
    if eol not in ("lf", "off"):
        eol = "lf"
    scope = verify_cfg.get("scope", "flag")
    if scope not in ("flag", "off"):
        scope = "flag"
    flag_keywords = verify_cfg.get("flag_keywords", [])
    if not isinstance(flag_keywords, list):
        flag_keywords = []
    flag_keywords = [
        item for item in flag_keywords if isinstance(item, str) and item
    ]
    if host_name:
        tree, numstat_out, unified_out, remote_err = verify_remote.collect(
            host, worktree, base_sha
        )
        if remote_err is not None:
            _error(remote_err)
            return 2
    else:
        tree = fingerprint.tree_fingerprint(worktree)
        numstat_out, unified_out, local_err = _local_diff(worktree, base_sha)
        if numstat_out is None:
            _error(local_err)
            return 2
    wt_path = Path(worktree)
    changed, hunks = _parse_changed(numstat_out, unified_out)
    brief_rel = ".packleader/run/brief_%s_r%d.md" % (member, n)
    report_rel = ".packleader/run/report_%s_r%d.md" % (member, n)
    if host_name:
        try:
            brief_raw = verify_remote.read_rel(host, worktree, tree, brief_rel)
            report_raw = verify_remote.read_rel(host, worktree, tree, report_rel)
        except verify_remote.VerifyRemoteError as exc:
            _error(exc)
            return 2
        if brief_raw is None:
            brief_text = ""
        else:
            brief_text = brief_raw.decode("utf-8", errors="replace")
        if report_raw is None:
            report_text = None
        else:
            report_text = report_raw.decode("utf-8", errors="replace")
    else:
        try:
            brief_text = wt_path.joinpath(
                *brief_rel.split("/")
            ).read_bytes().decode("utf-8", errors="replace")
        except OSError:
            brief_text = ""
        try:
            report_text = wt_path.joinpath(
                *report_rel.split("/")
            ).read_bytes().decode("utf-8", errors="replace")
        except OSError:
            report_text = None

    def _text_at(sha, path):
        """Return the text of `path` at commit `sha`, or now when `sha` is None."""
        if host_name:
            raw = verify_remote.read_rel(host, worktree, sha or tree, path)
        elif sha:
            raw = _git_bytes(worktree, "show", "%s:%s" % (sha, path))[0]
        else:
            try:
                raw = wt_path.joinpath(*path.split("/")).read_bytes()
            except OSError:
                raw = None
        return None if raw is None else raw.decode("utf-8", errors="replace")

    fails = []
    if report_text is None or not report_text.strip():
        fails.append("report %s is missing or empty" % report_rel)
        report_text = ""
    _brief_bullets = _judge_gate._bullets(brief_text.splitlines())
    _gates_cfg = cfg_entry.get("gates")
    if isinstance(_gates_cfg, dict):
        _gate_names = [
            str(key).lower() for key in _gates_cfg.keys()
        ]
    else:
        _gate_names = []

    def _is_gate_proof(bullet_text):
        low = " ".join(bullet_text.split()).lower()
        for name in _gate_names:
            if name and ("proven by gate " + name) in low:
                return True
        return False

    def _is_not_red(bullet_text):
        low = " ".join(bullet_text.split()).lower()
        if "red on base: none" in low:
            return True
        if "regression guard (passes on base" in low:
            return True
        if "regression guard (passes on the base" in low:
            return True
        return _is_gate_proof(bullet_text)

    all_gate_proofs = len(_brief_bullets) > 0 and all(
        _is_gate_proof(text) for _, text in _brief_bullets
    )
    all_not_red = len(_brief_bullets) > 0 and all(
        _is_not_red(text) for _, text in _brief_bullets
    )
    if _brief_bullets and not all_gate_proofs and not any(
        _matches_globs(path, test_globs) for path in changed
    ):
        fails.append(
            "brief has test bullets but no test file changed (test files match "
            "%s; members.%s.test_globs in .packleader/product.toml sets this)"
            % (", ".join(test_globs), member)
        )
    names = sorted(set(_TEST_NAME_RE.findall(report_text)))
    if names:
        bodies = []
        for path in sorted(changed):
            if not _matches_globs(path, test_globs):
                continue
            if host_name:
                raw = verify_remote.read_rel(host, worktree, tree, path)
                if raw is None:
                    continue
                bodies.append(raw.decode("utf-8", errors="replace"))
            else:
                try:
                    bodies.append(
                        wt_path.joinpath(
                            *path.split("/")
                        ).read_bytes().decode("utf-8", errors="replace")
                    )
                except OSError:
                    continue
        names = [
            name for name in names if not any(name in body for body in bodies)
        ]
        if names:
            stems = {path.rpartition("/")[2].split(".")[0] for path in changed}
            args = ["grep", "-I", "-o", "-w", "-F"]
            for name in names:
                args += ["-e", name]
            args += [sha for sha in (base_sha, tree) if sha]
            if host_name:
                known = remote_git.run_git(host, worktree, *args)[0] or ""
            else:
                known = _decode_path(_git_bytes(worktree, *args)[0] or b"")
            stems |= _names_in_files(known)
        for name in names:
            if name not in stems:
                fails.append(
                    "report names %s, which no changed test file contains"
                    % name
                )
    if eol == "lf":
        if host_name:
            cr_found = remote_git.cr_paths(host, worktree, base_sha, tree)
            if cr_found is None:
                fails.append("eol: not checked on host %s; run git -C \"%s\" diff -U0 %s %s there and look for added lines that end in CR" % (host_name, worktree, base_sha, tree))
            else:
                for path in cr_found:
                    fails.append("%s: added line ends with CR" % path)
        else:
            for path in _cr_fail_paths(changed, worktree, base_sha):
                fails.append("%s: added line ends with CR" % path)
    hints = []
    if any(text.endswith(": added line ends with CR") for text in fails):
        hints.append(CR_HINT)
    flags = []
    for path in sorted(changed):
        entry = changed[path]
        if entry["binary"] or not entry["added_lines"]:
            continue
        texts = [
            line.decode("utf-8", errors="replace").lower()
            for line in entry["added_lines"]
        ]
        for keyword in flag_keywords:
            if any(keyword.lower() in text for text in texts):
                flags.append("%s: %s" % (path, keyword))
        # The implementer's tool can blank a token-shaped literal that the brief gives (BL-210).
        if "[redacted]" not in brief_text.lower() and any("[redacted]" in text for text in texts):
            flags.append("%s: holds [REDACTED] that the brief does not: a token-shaped literal may be blanked" % path)
    stops, notes = verify_given.not_deleted(
        brief_text,
        [path for path in sorted(changed) if not changed[path]["binary"]],
        lambda path: _text_at(None, path),
        lambda path: _text_at(base_sha, path),
    )
    fails.extend(stops)
    if scope == "flag":
        flags.extend(notes)
        flags.extend(_scope_flags(brief_text, changed, hunks))
        flags.extend(verify_given.flags(
            brief_text,
            [path for path in sorted(changed) if not changed[path]["binary"]],
            lambda path: _text_at(None, path),
            lambda path: _text_at(base_sha, path),
        ))
        flags.extend(verify_given.lost_escapes(
            brief_text,
            [path for path in sorted(changed) if not changed[path]["binary"]],
            lambda path: _text_at(None, path),
        ))
        flags.extend(verify_given.beside(brief_text, changed, hunks, lambda path: _text_at(base_sha, path)))
        flags.extend(verify_tests.lost_flags(
            brief_text,
            {
                path: (entry["removed"], entry["added_lines"])
                for path, entry in changed.items()
                if not entry["binary"] and _matches_globs(path, test_globs)
            },
            lambda path: _text_at(base_sha, path),
            lambda path: _text_at(None, path),
        ))
    has_bullets = bool(_brief_bullets)
    no_compile = any(_says_no_compile(text) for _, text in _brief_bullets)
    if host_name:
        new_tests = sorted(
            path for path, entry in changed.items()
            if not entry["binary"] and _matches_globs(path, test_globs)
            and verify_remote.read_rel(host, worktree, tree, path) is not None
        )
    else:
        new_tests = sorted(
            path for path, entry in changed.items()
            if not entry["binary"] and _matches_globs(path, test_globs)
            and wt_path.joinpath(*path.split("/")).is_file()
        )
    earlier = []
    for k in rounds.unproven_before(data, member, n) if new_tests else ():
        old_brief = _text_at(None, ".packleader/run/brief_%s_r%d.md" % (member, k)) or ""
        if not all(_is_not_red(text) for _, text in _judge_gate._bullets(old_brief.splitlines())):
            earlier.append("round %d" % k)
    red_on_base = None
    red_tail = []
    red_fail = None
    kept = False
    if red_evidence is None and not no_red:
        red_evidence = _recorded_evidence(steps, tree)
        kept = red_evidence is not None
    if no_red and has_bullets and not all_not_red:
        red_fail = "--no-red refused: the brief has test bullets; pass --red-evidence FILE when the tests run outside test_cmd"
        fails.append(red_fail)
        red_on_base = {"skipped": "--no-red"}
    elif no_red and earlier:
        red_fail = (
            "--no-red refused: the brief of %s, not committed yet, has test bullets; "
            "pass --red-evidence FILE when the tests run outside test_cmd" % ", ".join(earlier)
        )
        fails.append(red_fail)
        red_on_base = {"skipped": "--no-red"}
    elif fails:
        red_on_base = {"skipped": "static checks failed"}
    elif no_red:
        red_on_base = {"skipped": "--no-red"}
    elif all_not_red and not earlier:
        red_on_base = {"skipped": "no test bullet expects red on base"}
    elif not new_tests:
        red_on_base = {"skipped": "no test files changed"}
    elif red_evidence is not None:
        if kept:
            hints.append("red evidence kept from the round's last pl verify: %s" % red_evidence)
        ev_data = None
        try:
            with open(red_evidence, "rb") as handle:
                ev_data = handle.read()
        except OSError as exc:
            red_fail = "red evidence %s: cannot read (%s)" % (
                red_evidence, exc,
            )
            fails.append(red_fail)
            red_on_base = {
                "evidence": os.path.abspath(red_evidence), "ok": False,
            }
        if ev_data is not None and not ev_data.strip():
            red_fail = "red evidence %s: empty" % red_evidence
            fails.append(red_fail)
            red_on_base = {
                "evidence": os.path.abspath(red_evidence), "ok": False,
            }
        elif ev_data is not None:
            text = ev_data.decode("utf-8", errors="replace")
            seen = set()
            missing = []
            for path in _evidence_files(brief_text, new_tests):
                name = _test_name(path)
                if not name or name in seen:
                    continue
                seen.add(name)
                if not _names_test(text, name):
                    missing.append(name)
            if missing:
                red_fail = (
                    "red evidence %s does not name %s (its text must hold each of these words: "
                    "a test file's name without folder and ending)" % (red_evidence, ", ".join(missing))
                )
                fails.append(red_fail)
                hints.append(
                    "one evidence file may hold the output of several runs: add what the test's own runner prints on the base; "
                    "for a test that nothing can run, the brief needs a line: No test: Do N because ..."
                )
                red_on_base = {
                    "evidence": os.path.abspath(red_evidence), "ok": False,
                }
            else:
                red_on_base = {
                    "evidence": os.path.abspath(red_evidence),
                    "sha256": hashlib.sha256(ev_data).hexdigest(),
                    "ok": True,
                }
    else:
        test_cmd = cfg_entry.get("test_cmd")
        busy_rc = cfg_entry.get("busy_rc")
        if isinstance(busy_rc, bool) or not isinstance(busy_rc, int):
            busy_rc = None
        cmd = _expand_test_cmd(test_cmd, new_tests) if isinstance(test_cmd, str) and test_cmd else None
        if not isinstance(test_cmd, str) or not test_cmd:
            red_fail = (
                "test_cmd missing for member %s "
                "(set members.%s.test_cmd in .packleader/product.toml, "
                'for example "python -m unittest {tests}")'
                % (member, member)
            )
            fails.append(red_fail)
            hints.append("a runner that takes class names, such as Gradle, needs {test_classes:--tests} in place of {tests}")
            red_on_base = {"rc": None, "ok": False}
        elif cmd is None:
            red_fail = "no test class name in the changed test files"
            fails.append(red_fail)
            red_on_base = {"rc": None, "ok": False}
        elif not early:
            if host_name:
                timeout_s = verify_cfg.get("red_timeout_s", _RED_TIMEOUT_S)
                try:
                    rc, out, timed_out = verify_remote.red_run(
                        root, host, worktree, base_sha, n, tree,
                        new_tests, cmd, timeout_s,
                    )
                except verify_remote.VerifyRemoteError as exc:
                    red_fail = "red-on-base: %s" % exc
                    fails.append(red_fail)
                    red_on_base = {"rc": None, "ok": False}
                else:
                    red_fail, red_on_base, red_tail = _red_result(
                        rc, out, timed_out, timeout_s, busy_rc, new_tests, no_compile
                    )
                    if red_fail:
                        fails.append(red_fail)
                        _keep_red(batch_dir, member, n, out, red_on_base, hints)
            else:
                norm_wt = os.path.normpath(worktree)
                red_path = os.path.join(
                    os.path.dirname(norm_wt),
                    ".redbase-%s-r%d" % (os.path.basename(norm_wt), n),
                )
                _clear_redbase(worktree, red_path)
                add_out, add_err = _git_bytes(
                    worktree, "worktree", "add", "--detach", red_path,
                    base_sha,
                )
                if add_out is None:
                    red_fail = "red-on-base: %s" % add_err
                    fails.append(red_fail)
                    red_on_base = {"rc": None, "ok": False}
                    _clear_redbase(worktree, red_path)
                else:
                    try:
                        _link_deps(wt_path, red_path)
                        for rel in new_tests:
                            dest = Path(red_path, *rel.split("/"))
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            dest.write_bytes(
                                wt_path.joinpath(*rel.split("/")).read_bytes()
                            )
                        timeout_s = verify_cfg.get("red_timeout_s", _RED_TIMEOUT_S)
                        rc, out, timed_out = _run_red(cmd, red_path, timeout_s)
                        red_fail, red_on_base, red_tail = _red_result(
                            rc, out, timed_out, timeout_s, busy_rc, new_tests, no_compile
                        )
                        if red_fail:
                            fails.append(red_fail)
                            _keep_red(batch_dir, member, n, out, red_on_base, hints)
                    finally:
                        _clear_redbase(worktree, red_path)
    if early and not fails:
        return 0
    full = red_on_base.pop("disk_full", "")
    if full:
        flags.append(
            "the red run's output says '%s': what it shows may come from the full disk and not from the base" % full
        )
    head_test = None
    if cfg_entry.get("head_test") is True and new_tests and not fails and not no_red and red_evidence is None:
        head_cmd = cfg_entry.get("test_cmd")
        head_cmd = _expand_test_cmd(head_cmd, new_tests) if isinstance(head_cmd, str) else None
        if head_cmd:
            head_fail, head_rc, red_tail = _head_run(
                root, host, worktree, head_cmd,
                verify_cfg.get("red_timeout_s", _RED_TIMEOUT_S), cfg_entry.get("busy_rc"),
            )
            head_test = {"rc": head_rc, "ok": head_fail is None}
            if head_fail:
                fails.append(head_fail)
    if earlier and all_not_red and "skipped" not in red_on_base:
        hints.append("the red run is for %s: not committed yet, and its tests must be red on base" % ", ".join(earlier))
    total_added = sum(entry["added"] for entry in changed.values())
    total_removed = sum(entry["removed"] for entry in changed.values())
    outcome = "fail" if fails else "ok"
    print(
        "verify %s r%s: %d files, +%d -%d"
        % (member, n, len(changed), total_added, total_removed)
    )
    for text in fails:
        print("FAIL %s" % text)
    for text in flags:
        print("FLAG %s" % text)
    for text in hints:
        print("HINT %s" % text)
    for line in red_tail:
        print(line)
    if "skipped" in red_on_base:
        print("red-on-base: skipped (%s)" % red_on_base["skipped"])
    elif red_on_base.get("ok") and "evidence" in red_on_base:
        print(
            "red-on-base: ok (evidence %s, sha256 %s, not run by pl)"
            % (
                red_on_base["evidence"],
                red_on_base["sha256"][:12],
            )
        )
    elif red_on_base.get("ok"):
        print("red-on-base: ok (rc %s)" % red_on_base["rc"])
    elif red_on_base.get("busy"):
        print("red-on-base: not run (rc %s, busy_rc)" % red_on_base["rc"])
    elif red_on_base.get("not_shown"):
        print("red-on-base: not shown (rc %s)" % red_on_base["rc"])
    else:
        print("red-on-base: FAIL %s" % red_fail)
    if head_test and head_test["ok"]:
        print("new tests on the round's code: ok (rc 0)")
    print("verify: %s" % outcome)
    try:
        fresh = state.load(batch)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    findings = [{"kind": "fail", "text": text} for text in fails]
    findings += [{"kind": "flag", "text": text} for text in flags]
    try:
        state.set_step(
            fresh, member, n, "verify",
            outcome=outcome, findings=findings,
            stat={
                "files": len(changed), "added": total_added,
                "removed": total_removed,
            },
            red_on_base=red_on_base,
            tree=tree,
            **({"head_test": head_test} if head_test else {}),
        )
        state.save(batch, fresh)
        state.write_tracker(batch, fresh)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    return 0 if outcome == "ok" else 1
