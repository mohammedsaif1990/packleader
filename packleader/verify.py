"""Static checks over one implement round (`pl verify`, B5b-2)."""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path

from . import config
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
_BRIEF_BULLET_RE = re.compile(r"^- T\d+", re.MULTILINE)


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


def run(root, batch_dir, member=None, round_n=None) -> int:
    """Check the round diff for report/test and line-ending rules."""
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
    if "implement" not in steps:
        _error(
            "round %s of %s has no implement; run pl implement first"
            % (n, member)
        )
        return 2
    worktree = rnd.get("worktree")
    if not isinstance(worktree, str) or not os.path.isdir(worktree):
        _error(
            "worktree %s for round %s of %s is not a directory"
            % (worktree, n, member)
        )
        return 2
    base_sha = rnd.get("base_sha")
    if not isinstance(base_sha, str) or not base_sha:
        _error("round %s of %s has no base commit" % (n, member))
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
    flag_keywords = verify_cfg.get("flag_keywords", [])
    if not isinstance(flag_keywords, list):
        flag_keywords = []
    flag_keywords = [
        item for item in flag_keywords if isinstance(item, str) and item
    ]
    diff_args = [
        "-c", "core.autocrlf=false",
        "-c", "core.quotepath=false",
        "diff", "--no-color", "--no-ext-diff", "--no-renames",
    ]
    numstat_out, numstat_err = _git_bytes(
        worktree, *(diff_args + ["--numstat", base_sha])
    )
    if numstat_out is None:
        _error(numstat_err)
        return 2
    unified_out, unified_err = _git_bytes(
        worktree, *(diff_args + ["--unified=0", base_sha])
    )
    if unified_out is None:
        _error(unified_err)
        return 2
    listed_out, listed_err = _git_bytes(
        worktree, "ls-files", "-z", "--others", "--exclude-standard"
    )
    if listed_out is None:
        _error(listed_err)
        return 2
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
        elif raw.startswith(b"Binary files "):
            in_hunk = False
        elif in_hunk and current is not None and raw.startswith(b"+"):
            entry = changed.get(current)
            if entry is not None and not entry["binary"]:
                entry["added_lines"].append(raw[1:])
    wt_path = Path(worktree)
    for name_raw in listed_out.split(b"\0"):
        if not name_raw:
            continue
        path = _decode_path(name_raw)
        if not path or path in changed:
            continue
        try:
            content = wt_path.joinpath(*path.split("/")).read_bytes()
        except OSError:
            continue
        if b"\x00" in content[:8000]:
            changed[path] = {
                "binary": True, "added": 0, "removed": 0, "added_lines": [],
            }
            continue
        lines = content.split(b"\n")
        if lines and lines[-1] == b"":
            lines.pop()
        changed[path] = {
            "binary": False, "added": len(lines), "removed": 0,
            "added_lines": lines,
        }
    brief_rel = ".packleader/run/brief_%s_r%d.md" % (member, n)
    report_rel = ".packleader/run/report_%s_r%d.md" % (member, n)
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
    fails = []
    if report_text is None or not report_text.strip():
        fails.append("report %s is missing or empty" % report_rel)
        report_text = ""
    if _BRIEF_BULLET_RE.search(brief_text) is not None and not any(
        _matches_globs(path, test_globs) for path in changed
    ):
        fails.append("brief has test bullets but no test file changed")
    names = sorted(set(_TEST_NAME_RE.findall(report_text)))
    if names:
        bodies = []
        for path in sorted(changed):
            if not _matches_globs(path, test_globs):
                continue
            try:
                bodies.append(
                    wt_path.joinpath(
                        *path.split("/")
                    ).read_bytes().decode("utf-8", errors="replace")
                )
            except OSError:
                continue
        for name in names:
            if not any(name in body for body in bodies):
                fails.append(
                    "report names %s, which no changed test file contains"
                    % name
                )
    if eol == "lf":
        for path in sorted(changed):
            entry = changed[path]
            if entry["binary"]:
                continue
            if any(line.endswith(b"\r") for line in entry["added_lines"]):
                fails.append("%s: added line ends with CR" % path)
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
        )
        state.save(batch, fresh)
        state.write_tracker(batch, fresh)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    return 0 if outcome == "ok" else 1
