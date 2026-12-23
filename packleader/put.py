"""Place a judged brief in a member worktree and open a round (B5a-3)."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from . import config
from . import remote_git
from . import worktree
from .agents import template
from .judge import history as _history
from .pipeline import state


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _git(repo, *args):
    """Run git; return (stdout stripped, "") or (None, message)."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
            **extra,
        )
    except OSError as exc:
        return (None, str(exc))
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        if not err:
            err = "git %s exited %d" % (" ".join(args), proc.returncode)
        return (None, err)
    return ((proc.stdout or "").strip(), "")


def _changed_lines(old, new) -> int:
    """Count the lines that differ between two byte strings."""
    a = old.splitlines()
    b = new.splitlines()
    total = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            total += max(i2 - i1, j2 - j1)
    return total


def _find_brief(batch_dir, brief):
    """Return the path of `brief`: as given, else a bare file name in `batch_dir`."""
    given = Path(brief)
    if not given.is_file() and given.name == str(brief):
        inside = Path(batch_dir) / given.name
        if inside.is_file():
            return str(inside)
    return brief


def run(root, batch_dir, brief, slug, member=None) -> int:
    """Place `brief` in the `<slug>` worktree and open a round.

    Return the process exit code.
    """
    if not Path(batch_dir).is_dir():
        _error(
            "batch folder %s not found; make the folder first "
            "(pl put writes its state.json)" % batch_dir
        )
        return 2
    brief = _find_brief(batch_dir, brief)
    if not Path(brief).is_file():
        _error("%s not found" % brief)
        return 2
    try:
        brief_bytes = Path(brief).read_bytes()
    except OSError as exc:
        _error(exc)
        return 2
    sha = hashlib.sha1(brief_bytes).hexdigest()
    name = Path(brief).name
    history_path = _history.history_file(root, brief)
    if not history_path.exists():
        _error("%s has no judge history under %s; run pl judge run with this --root first" % (name, history_path.parent.parent))
        return 2
    try:
        history = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        _error("bad judge history %s" % history_path)
        return 2
    if not isinstance(history, list) or not history:
        _error("bad judge history %s" % history_path)
        return 2
    last = history[-1]
    result = last.get("result") if isinstance(last, dict) else None
    if result not in ("ok", "accepted"):
        _error("last judge try of %s did not pass (%s)" % (name, result))
        return 2
    judged = last.get("doc_sha1") if isinstance(last, dict) else None
    if judged is None:
        _error("%s was judged by an older pl; judge it again" % name)
        return 2
    edit_fields = {}
    if judged != sha:
        limit = config.judge_edit_lines(config.load(root).data)
        copy = _history.doc_copy(history_path, judged)
        if limit > 0 and copy.is_file():
            try:
                old_bytes = copy.read_bytes()
            except OSError:
                old_bytes = None
            if old_bytes is not None:
                edited = _changed_lines(old_bytes, brief_bytes)
                if edited <= limit:
                    print("brief %s changed %d line(s) since its passing judge try (limit %d); placing it" % (name, edited, limit))
                    edit_fields = {"edit_lines": edited, "judged_sha1": judged}
                else:
                    _error("%s changed %d lines since its last judge try (limit %d); judge it again" % (name, edited, limit))
                    return 2
            else:
                _error("%s changed since its last judge try; judge it again" % name)
                return 2
        else:
            if limit == 0:
                message = "%s changed since its last judge try; judge it again (to place a small edit without a new try, set [judge] edit_lines = N in product.toml; N is the most lines that may change)" % name
            else:
                message = "%s changed since its last judge try; judge it again (the text of the judged brief was not kept, so the edit cannot be measured)" % name
            _error(message)
            return 2
    found, code = worktree.locate(root, slug, member)
    if found is None:
        return code
    wt_path, member_id = found
    host, host_code = worktree.host_of(root, member)
    if host_code != 0:
        return host_code
    if host is not None:
        wt_text = str(wt_path)
        base_sha, base_err = remote_git.run_git(
            host, wt_text, "rev-parse", "HEAD"
        )
        if base_sha is None:
            _error(base_err)
            return 1
        try:
            data = state.load(batch_dir)
        except (state.StateError, OSError) as exc:
            _error(exc)
            return 2
        highest = 0
        members = data.get("members")
        if isinstance(members, dict):
            current = members.get(member_id)
            if isinstance(current, dict):
                for rnd in current.get("rounds", []):
                    num = rnd.get("n") if isinstance(rnd, dict) else None
                    if isinstance(num, int) and not isinstance(num, bool):
                        if num > highest:
                            highest = num
        n_next = highest + 1
        dest_rel = ".packleader/run/brief_%s_r%d.md" % (member_id, n_next)
        run_dir = remote_git.join(wt_text, ".packleader/run")
        made, made_err = remote_git.mkdir(host, run_dir)
        if made is None:
            _error(made_err)
            return 2
        wrote, wrote_err = remote_git.write_ignore(host, wt_text)
        if wrote is None:
            _error(wrote_err)
            return 2
        remote_dest = remote_git.join(wt_text, dest_rel)
        up_err = remote_git.upload(host, str(brief), remote_dest)
        if up_err is not None:
            _error(up_err)
            return 2
        n = state.add_round(
            data,
            member_id,
            brief=str(brief),
            brief_sha1=sha,
            worktree=wt_text,
            branch=slug,
            base_sha=base_sha,
            host=host.name,
        )
        report_rel = ".packleader/run/report_%s_r%d.md" % (member_id, n)
        try:
            state.set_step(data, member_id, n, "put", dest=dest_rel, **edit_fields)
            state.save(batch_dir, data)
            state.write_tracker(batch_dir, data)
        except (state.StateError, OSError) as exc:
            _error(exc)
            return 2
        print("round %d for %s on %s in %s" % (n, member_id, host.name, wt_text))
        print("brief %s" % dest_rel)
        print("prompt: %s" % template.implementer_prompt(dest_rel, report_rel))
        return 0
    base_sha, base_err = _git(str(wt_path), "rev-parse", "HEAD")
    if base_sha is None:
        _error(base_err)
        return 1
    try:
        data = state.load(batch_dir)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    n = state.add_round(
        data,
        member_id,
        brief=str(brief),
        brief_sha1=sha,
        worktree=str(wt_path),
        branch=slug,
        base_sha=base_sha,
    )
    run_dir = Path(wt_path) / ".packleader" / "run"
    dest_rel = ".packleader/run/brief_%s_r%d.md" % (member_id, n)
    report_rel = ".packleader/run/report_%s_r%d.md" % (member_id, n)
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        ignore = run_dir / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        (Path(wt_path) / dest_rel).write_bytes(brief_bytes)
    except OSError as exc:
        _error(exc)
        return 2
    try:
        state.set_step(data, member_id, n, "put", dest=dest_rel, **edit_fields)
        state.save(batch_dir, data)
        state.write_tracker(batch_dir, data)
    except (state.StateError, OSError) as exc:
        _error(exc)
        return 2
    print("round %d for %s in %s" % (n, member_id, wt_path))
    print("brief %s" % dest_rel)
    print("prompt: %s" % template.implementer_prompt(dest_rel, report_rel))
    return 0
