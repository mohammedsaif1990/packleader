"""One judged try: pinned read, gate, prompt, agent, score, history (B4c)."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from .. import drive
from .. import fingerprint
from .. import jobs
from .. import locks
from .. import plan
from ..agents import template
from ..product import Product
from . import cites as _cites
from . import gate as _gate
from . import history as _history
from . import prompt as _prompt
from . import score as _score

MAX_TRIES = 3
MAX_VOID = 3
WT_TRIES = 300
WT_PAUSE_S = 0.2
WT_KEEP_S = 24 * 3600
WT_LAST = 3
WT_BUSY_S = 2 * 3600
VOID_NOTE = "NOTE no judgement, so no try is used: run the same command again"

SNAPSHOT_NOTE = (
    "HEAD is a snapshot made for this review: commit %s plus the changes on disk that are not committed. "
    "A document that names %s as its base is right."
)

RUN_PROMPT = (
    "Follow the judge prompt in %s exactly (read it first). "
    "You are read-only. End with only the JSON line."
)


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _series(judged):
    """Return the computed scores since the last ok or accepted try."""
    series = []
    for entry in judged:
        result = entry.get("result") if isinstance(entry, dict) else None
        if result in ("ok", "accepted"):
            series = []
            continue
        value = entry.get("computed") if isinstance(entry, dict) else None
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        series.append(value)
    return series


def _warn(msg):
    print("packleader: warning: %s" % msg, file=sys.stderr)


def _drop(path):
    try:
        path.unlink()
    except OSError:
        pass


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


def _worktree_commit(worktree, repo_dir):
    """A commit that holds worktree as it is on disk, as (sha, ""), or (None, message)."""
    if not os.path.isdir(worktree):
        return (None, "not a directory")
    own = _cites.repository(worktree)
    if own is None or own != _cites.repository(str(repo_dir)):
        return (None, "not a worktree of the repository in %s" % os.path.abspath(str(repo_dir)))
    return fingerprint.snapshot(worktree)


def _doc_tree(document, repo_dir):
    """The git tree that holds document and its HEAD commit, and whether that commit is in repo_dir; (None, None, False) outside a git tree."""
    top, _ = _git(os.path.dirname(os.path.abspath(document)), "rev-parse", "--show-toplevel")
    if not top:
        return (None, None, False)
    top = os.path.realpath(top)
    head, _ = _git(top, "rev-parse", "HEAD")
    if not head:
        return (top, None, False)
    known, _ = _git(repo_dir, "cat-file", "-e", head + "^{commit}")
    return (top, head, known is not None)


def _norm_path(path):
    """Normalize for worktree comparison (D3)."""
    text = str(Path(path).resolve()).replace("\\", "/")
    if os.name == "nt":
        text = text.lower()
    return text


def _entry_head(listing, wt_dir):
    """Return the HEAD sha listed for wt_dir, or None when absent."""
    want = _norm_path(wt_dir)
    path = None
    head = None
    for line in listing.splitlines() + [""]:
        if line.startswith("worktree "):
            path = line[len("worktree "):]
            head = None
        elif line.startswith("HEAD "):
            head = line[len("HEAD "):].strip()
        elif line == "":
            if path is not None and _norm_path(path) == want:
                return head
            path = None
            head = None
    return None


def _wait_lock(directory, name):
    """Take the named lock in `directory`, waiting while another judge holds it; None when it never frees."""
    for attempt in range(WT_TRIES):
        try:
            return locks.acquire(name, directory=directory)
        except locks.LockBusy:
            if attempt == WT_TRIES - 1:
                return None
            time.sleep(WT_PAUSE_S)


def _ensure_worktree(judge_dir, repo_dir, wt_dir, sha, short):
    lock = _wait_lock(judge_dir / "locks", "wt-" + locks.worktree_key(wt_dir))
    if lock is None:
        _error("another judge is preparing the checkout %s" % wt_dir)
        return 2
    try:
        if wt_dir.exists():
            listing, list_err = _git(repo_dir, "worktree", "list", "--porcelain")
            if listing is None:
                _error(list_err)
                return 2
            if _entry_head(listing, str(wt_dir)) != sha:
                _error("worktree %s is not at %s" % (wt_dir, short))
                return 2
        else:
            try:
                wt_dir.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                _error(exc)
                return 2
            added, add_err = _git(
                repo_dir, "worktree", "add", "--detach", str(wt_dir), sha
            )
            if added is None:
                _error(add_err)
                return 2
        return 0
    finally:
        lock.release()


def checkouts(root):
    base = os.environ.get("PACKLEADER_JUDGE_DIR")
    if not base:
        base = str(Path.home() / ".packleader" / "judge")
    base = os.path.abspath(base)
    return Path(base) / locks.worktree_key(root)


def _mark_used(judge_dir, wt_dir):
    try:
        target = judge_dir / "used" / wt_dir.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_utc_now() + "\n", encoding="utf-8")
    except OSError:
        pass


def _prune_worktrees(judge_dir, keep, now=None, most=WT_LAST):
    """Remove judge checkouts under judge_dir/wt idle for WT_KEEP_S or more, and those idle for WT_BUSY_S or more ranked most or higher per member; return how many."""
    if now is None:
        now = time.time()
    try:
        children = sorted((judge_dir / "wt").iterdir())
    except OSError:
        return 0
    lasts = {}
    for child in children:
        if not child.is_dir():
            continue
        stamp = judge_dir / "used" / child.name
        try:
            if stamp.exists():
                lasts[child.name] = stamp.stat().st_mtime
            else:
                lasts[child.name] = child.stat().st_mtime
        except OSError:
            continue
    ranks = {}
    members = {}
    for name in lasts:
        member = name.rpartition("-")[0]
        members.setdefault(member, []).append(name)
    for names in members.values():
        names.sort(key=lambda name: lasts[name], reverse=True)
        for rank, name in enumerate(names):
            ranks[name] = rank
    count = 0
    for child in children:
        if not child.is_dir():
            continue
        if child.name == keep.name:
            continue
        if child.name not in lasts:
            continue
        last = lasts[child.name]
        rank = ranks[child.name]
        if now - last < WT_KEEP_S and not (
            now - last >= WT_BUSY_S and rank >= most
        ):
            continue
        stamp = judge_dir / "used" / child.name
        try:
            lock = locks.acquire(
                "wt-" + locks.worktree_key(child),
                directory=judge_dir / "locks",
            )
        except locks.LockBusy:
            continue
        try:
            try:
                if stamp.exists():
                    last = stamp.stat().st_mtime
                else:
                    last = child.stat().st_mtime
            except OSError:
                continue
            if now - last < WT_KEEP_S and not (
                now - last >= WT_BUSY_S and rank >= most
            ):
                continue
            top, _ = _git(child, "rev-parse", "--show-toplevel")
            if top is None or _norm_path(top) != _norm_path(child):
                continue
            common, _ = _git(child, "rev-parse", "--git-common-dir")
            if common is None:
                continue
            common_path = Path(common)
            if not common_path.is_absolute():
                common_path = child / common_path
            if common_path.name == ".git":
                repo = common_path.parent
            else:
                repo = common_path
            done, _ = _git(repo, "worktree", "remove", "--force", str(child))
            if done is None:
                continue
            count += 1
            _drop(stamp)
        finally:
            lock.release()
    return count


def _last_line(text):
    """The last line of `text` that holds something, cut to 200 characters; "" when there is none."""
    lines = _score._ANSI_RE.sub("", text).split("\n")
    return next((line.strip()[:200] for line in reversed(lines) if line.strip()), "")


def _utc_now():
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _product_root(root):
    """Return (root, note): the main checkout of a linked worktree that has no product.toml of its own, else root unchanged."""
    if os.path.isfile(os.path.join(str(root), ".packleader", "product.toml")):
        return (root, None)
    out, _err = _git(root, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if out is None:
        return (root, None)
    lines = out.splitlines()
    if len(lines) != 2:
        return (root, None)
    git_dir, common = lines
    if os.path.normcase(os.path.realpath(git_dir)) == os.path.normcase(os.path.realpath(common)):
        return (root, None)
    if Path(common).name != ".git":
        return (root, None)
    main = Path(common).resolve().parent
    if not os.path.isfile(str(main / ".packleader" / "product.toml")):
        return (root, None)
    return (str(main), "no .packleader/product.toml in %s; using the product root %s, the main checkout of this worktree" % (os.path.abspath(str(root)), main))


def _member_repo(product, root, member_id):
    """Return (folder, where it came from, "") for the member's repository, or (None, None, what is wrong)."""
    entry = product.members[member_id]
    if entry.judge_path:
        candidate, repo_from = Path(entry.judge_path), "judge_path"
    elif entry.host != "local":
        return (
            None,
            None,
            "member %s is on host %s: set members.%s.judge_path to a clone "
            "of its repository on this machine" % (member_id, entry.host, member_id),
        )
    elif entry.path:
        candidate, repo_from = Path(entry.path), "path"
    else:
        if entry.remote:
            urls, _urls_err = _git(
                str(root), "config", "--get-regexp", r"^remote\..*\.url$"
            )
            known = []
            for line in (urls or "").splitlines():
                pair = line.split(None, 1)
                if len(pair) == 2:
                    known.append(pair[1].strip())
            if entry.remote not in known:
                return (
                    None,
                    None,
                    "member %s has no path and its remote is not a remote of "
                    "%s: set members.%s.path or members.%s.judge_path to its "
                    "clone on this machine"
                    % (member_id, os.path.abspath(str(root)), member_id, member_id),
                )
        return (str(root), "the product root", "")
    return (str(candidate if candidate.is_absolute() else Path(root) / candidate), repo_from, "")


def _sha_at(repo_dir, ref):
    """Return (the commit of ref in repo_dir, "") with one fetch if it is missing, or (None, what is wrong)."""
    sha, _err = _git(repo_dir, "rev-parse", "--verify", ref + "^{commit}")
    if sha:
        return (sha, "")
    fetched, fetch_err = _git(repo_dir, "fetch", "--quiet")
    if fetched is not None:
        sha, _err = _git(repo_dir, "rev-parse", "--verify", ref + "^{commit}")
        if sha:
            return (sha, "")
        return (None, "ref %s is not in %s, even after git fetch there" % (ref, os.path.abspath(str(repo_dir))))
    return (None, "ref %s is not in %s, and git fetch there failed: %s" % (ref, os.path.abspath(str(repo_dir)), fetch_err))


def judge(
    document,
    source,
    root=".",
    member=None,
    ref="HEAD",
    timeout=None,
    extra_try=False,
    parent=None,
    cite_roots=None,
    worktree=None,
    gate_only=False,
    cite_members=None,
):
    """Run one judged try, or with gate_only just its gate; return the process exit code.

    With worktree, that folder is judged as it is on disk and ref is not used.
    """
    if parent is not None:
        try:
            raw = Path(parent).read_bytes()
            parent_text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            _error("cannot read %s: %s" % (parent, type(exc).__name__))
            return 2
        found = plan.parent_context(parent_text)
        if found is None:
            _error("%s: no ## Goal section" % parent)
            return 2
        goal, constraints = found
        parent_sha = hashlib.sha256(raw).hexdigest()
        parent_block = _prompt.parent_block(goal, constraints)
        extra = {"parent_sha256": parent_sha}
    else:
        parent_block = ""
        extra = {}
    root, note = _product_root(root)
    if note:
        _warn(note)
    loaded = config.load(root)
    for warning in loaded.warnings:
        _warn(warning)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return 2
    try:
        product = Product.from_config(loaded.data)
    except ValueError as exc:
        _error(exc)
        return 2
    if member is not None:
        if member not in product.members:
            _error("unknown member %s" % member)
            return 2
        member_id = member
    elif len(product.members) == 1:
        member_id = next(iter(product.members))
    else:
        _error(
            "--member is required (members: %s)"
            % ", ".join(product.members)
        )
        return 2
    if cite_roots is None:
        cite_roots = []
    abs_roots = []
    for d in cite_roots:
        if not os.path.isdir(d):
            _error("--cite-root %s is not a directory" % d)
            return 2
        abs_roots.append(os.path.abspath(d))
    cite_roots = abs_roots
    repo_dir, repo_from, repo_err = _member_repo(product, root, member_id)
    if repo_err:
        _error(repo_err)
        return 2
    cite_specs = []
    for spec in cite_members or []:
        name, _, at = spec.partition("@")
        if name not in product.members:
            _error("--cite-member %s: unknown member %s" % (spec, name))
            return 2
        other_dir, _from, other_err = _member_repo(product, root, name)
        if other_err:
            _error(other_err)
            return 2
        cite_specs.append((name, other_dir, at or "HEAD"))
    try:
        doc_text = Path(document).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        _error(exc)
        return 2
    try:
        doc_bytes = Path(document).read_bytes()
        doc_sha1 = hashlib.sha1(doc_bytes).hexdigest()
    except OSError as exc:
        _error(exc)
        return 2
    if worktree is not None:
        ref, snap_err = _worktree_commit(worktree, repo_dir)
        if ref is None:
            _error("--worktree %s: %s" % (worktree, snap_err))
            return 2
    sha, sha_err = _sha_at(repo_dir, ref)
    if sha_err:
        _error(sha_err)
        return 2
    found = []
    for name, other_dir, at in cite_specs:
        other_sha, sha_err = _sha_at(other_dir, at)
        if sha_err:
            _error(sha_err)
            return 2
        found.append((name, other_dir, at, other_sha))
    short = sha[:12]
    server_note = ""
    if worktree is not None:
        under, _err = _git(repo_dir, "rev-parse", "--short=12", sha + "^")
        if under:
            server_note = SNAPSHOT_NOTE % (under, under)
        ref = "%s as on disk" % os.path.realpath(worktree)
    print(
        "%s member %s in %s (%s) at %s (%s)"
        % ("checking" if gate_only else "judging", member_id, os.path.abspath(repo_dir), repo_from, ref, short),
        flush=True,
    )
    doc_top, doc_head, doc_known = _doc_tree(document, repo_dir)
    extra = dict(extra)
    extra["doc_tree"] = doc_top
    extra["doc_tree_head"] = doc_head
    if cite_roots:
        print(
            "cites also read: %s (as on disk, not at a ref)"
            % ", ".join(cite_roots),
            flush=True,
        )
    judge_dir = _history.store(root)
    co_dir = checkouts(root)
    wt_dir = co_dir / "wt" / ("%s-%s" % (member_id, short))
    try:
        ignore = judge_dir / ".gitignore"
        if not ignore.exists():
            ignore.parent.mkdir(parents=True, exist_ok=True)
            ignore.write_text("*\n", encoding="utf-8")
    except OSError:
        pass
    _mark_used(co_dir, wt_dir)
    code = _ensure_worktree(co_dir, repo_dir, wt_dir, sha, short)
    if code:
        return code
    member_wts = []
    for name, other_dir, at, other_sha in found:
        other_wt = co_dir / "wt" / ("%s-%s" % (name, other_sha[:12]))
        _mark_used(co_dir, other_wt)
        code = _ensure_worktree(co_dir, other_dir, other_wt, other_sha, other_sha[:12])
        if code:
            return code
        print("cites also read: member %s at %s (%s)" % (name, at, other_sha[:12]), flush=True)
        member_wts.append(str(other_wt))
    pruned = _prune_worktrees(co_dir, wt_dir)
    try:
        others = sorted(co_dir.parent.iterdir())
    except OSError:
        others = []
    for other in others:
        if not other.is_dir():
            continue
        if other.name == co_dir.name:
            continue
        pruned += _prune_worktrees(other, other / "wt" / "-")
    pruned += _prune_worktrees(judge_dir, judge_dir / "wt" / "-", most=0)
    try:
        (judge_dir / "wt").rmdir()
    except OSError:
        pass
    if pruned:
        print("removed %d old judge checkout(s)" % pruned, flush=True)
    _judge = loaded.data.get("judge")
    if isinstance(_judge, dict) and isinstance(_judge.get("gate_modules"), list):
        module_paths = _judge.get("gate_modules")
    else:
        module_paths = []
    problems = _gate.check(
        _gate.document(doc_text), [str(wt_dir)] + member_wts + list(cite_roots),
        max_items=config.judge_max_items(loaded.data),
        disk_roots=list(cite_roots),
        own=[repo_dir] + [other_dir for _name, other_dir, _at, _sha in found],
        globs=_gate.member_globs(loaded.data, member_id),
    )
    problems.extend(
        _gate.run_modules(
            _gate.document(doc_text), [str(wt_dir)], module_paths, root
        )
    )
    if problems:
        for problem in problems:
            print("- %s" % problem)
        hint = _cites.member_hint(problems, list(product.members))
        if hint:
            print(hint)
        if any(isinstance(problem, str) and problem.startswith("cite: ") for problem in problems):
            line = "cites read from: %s (%s at %s)" % (os.path.realpath(str(wt_dir)), ref, short)
            for other_wt, (name, _dir, at, other_sha) in zip(member_wts, found):
                line += ", %s (member %s at %s, %s)" % (os.path.realpath(other_wt), name, at, other_sha[:12])
            if cite_roots:
                line += ", " + ", ".join(os.path.realpath(r) for r in cite_roots) + " (as on disk)"
            print(line)
            if doc_head and doc_head != sha and doc_known and worktree is None:
                print("note: %s lies in the git tree %s at %s, not at %s; if it was cited there, commit it and run again with --ref %s" % (document, doc_top, doc_head[:12], short, doc_head[:12]))
        print("GATE: fail %d problems" % len(problems))
        return 1
    for note in _gate.notes(_gate.document(doc_text)):
        print(note)
    print("GATE: ok")
    if gate_only:
        return 0
    stem = Path(document).stem
    history_path = _history.history_file(root, document)
    state_dir = history_path.parent
    if not history_path.exists():
        history = []
    else:
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            _error("bad history file %s" % history_path)
            return 2
        if not isinstance(history, list):
            _error("bad history file %s" % history_path)
            return 2
    try:
        source_text = Path(source).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        _error(exc)
        return 2
    judge_table = loaded.data.get("judge")
    if not isinstance(judge_table, dict):
        judge_table = {}
    rule_paths = judge_table.get("rules")
    if not isinstance(rule_paths, list):
        rule_paths = []
    parts = []
    for rel in rule_paths:
        candidate = Path(rel)
        if candidate.is_absolute():
            full = candidate
        else:
            full = Path(root) / candidate
        try:
            parts.append(full.read_text(encoding="utf-8").strip())
        except (OSError, UnicodeError) as exc:
            _error(exc)
            return 2
    try:
        built = _prompt.build(
            document=doc_text,
            source=source_text,
            repo_path=str(wt_dir),
            branch=ref,
            sha=sha,
            rules="; ".join(parts),
            server_note=server_note,
            parent_block=parent_block,
        )
    except _prompt.PromptError as exc:
        _error(exc)
        return 2
    prompt_sha1 = hashlib.sha1(built.encode("utf-8")).hexdigest()
    judged = _history.scored(history)
    if judged and judged[-1].get("prompt_sha1") == prompt_sha1:
        _error("unchanged prompt: revise the document before the next try")
        return 2
    n = len(judged) + 1
    void = 0
    for entry in reversed(history):
        if isinstance(entry, dict) and entry.get("result") in _history.SCORED:
            break
        void += 1
    if void >= MAX_VOID and not extra_try:
        _error(
            "%d runs in a row on %s gave no judgement: check the judge agent, "
            "then rerun with --extra-try" % (void, document)
        )
        return 3
    prompt_name = ".pl-judge-prompt-%s.md" % secrets.token_hex(6)
    prompt_file = wt_dir / prompt_name
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / ("prompt_t%d.md" % n)).write_text(
            built, encoding="utf-8", newline="\n"
        )
        prompt_file.write_text(built, encoding="utf-8", newline="\n")
    except OSError as exc:
        _error(exc)
        return 2
    role = product.roles["judge"]
    try:
        tpl = template.resolve(role.agent, loaded.data)
    except template.AgentError as exc:
        _drop(prompt_file)
        _error(exc)
        return 2
    if timeout is not None:
        timeout_s = timeout * 60
    else:
        timeout_s = None
    def _started(job_id):
        print("judge try %d of at least %d: job %s started" % (n, MAX_TRIES, job_id), flush=True)
        print("to cancel it: pl job stop %s" % job_id, flush=True)
    try:
        result = template.run_and_wait(
            root,
            tpl,
            "ro",
            workdir=str(wt_dir),
            prompt=RUN_PROMPT % prompt_name,
            model=role.model,
            effort=role.effort,
            tag="judge-%s-t%d" % (stem, n),
            timeout_s=timeout_s,
            on_start=_started,
        )
    except (template.AgentError, jobs.JobError, OSError) as exc:
        _error(exc)
        return 2
    finally:
        _drop(prompt_file)
    print("judge try %d of at least %d: job %s" % (n, MAX_TRIES, result.job_id))
    slept = template.slept_note(result)
    void_note = "NOTE %s, which may have cut it off\n%s" % (slept, VOID_NOTE) if slept else VOID_NOTE
    try:
        raw_text = jobs.output(root, result.job_id)
    except (OSError, jobs.JobError) as exc:
        print("RESULT: fail unscorable (output: %s)" % exc)
        print(void_note)
        history.append(
            {
                "try": n,
                "at": _utc_now(),
                "member": member_id,
                "ref": ref,
                "sha": sha,
                "prompt_sha1": prompt_sha1,
                "job": result.job_id,
                "model_score": None,
                "computed": None,
                "result": "unscorable",
                "doc_sha1": doc_sha1,
                **extra,
            }
        )
        try:
            history_path.write_text(
                json.dumps(history, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        except OSError as exc:
            _error(exc)
            return 2
        return 1
    raw_path = state_dir / ("raw_t%d.md" % n)
    try:
        raw_path.write_text(raw_text, encoding="utf-8", newline="\n")
    except OSError as exc:
        _error(exc)
        return 2
    if result.state != "DONE":
        why = "timed out" if result.timed_out else result.detail
        print("RESULT: fail job %s%s" % (result.state, " (%s)" % why if why else ""))
        print(void_note)
        history.append(
            {
                "try": n,
                "at": _utc_now(),
                "member": member_id,
                "ref": ref,
                "sha": sha,
                "prompt_sha1": prompt_sha1,
                "job": result.job_id,
                "model_score": None,
                "computed": None,
                "result": "job %s" % result.state,
                "doc_sha1": doc_sha1,
                **extra,
            }
        )
        try:
            history_path.write_text(
                json.dumps(history, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        except OSError as exc:
            _error(exc)
            return 2
        return 1
    try:
        data = _score.parse(raw_text)
    except _score.ScoreError as exc:
        _error(exc)
        print("RESULT: fail unscorable (%s)" % raw_path)
        print("NOTE the judge agent's reply ends: %s" % (_last_line(raw_text) or "(it is empty)"))
        print(void_note)
        history.append(
            {
                "try": n,
                "at": _utc_now(),
                "member": member_id,
                "ref": ref,
                "sha": sha,
                "prompt_sha1": prompt_sha1,
                "job": result.job_id,
                "model_score": None,
                "computed": None,
                "result": "unscorable",
                "doc_sha1": doc_sha1,
                **extra,
            }
        )
        try:
            history_path.write_text(
                json.dumps(history, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        except OSError as exc:
            _error(exc)
            return 2
        return 1
    computed, lines = _score.compute(data["defects"])
    print("model score %s | %s" % (data["score"], data["reason"]))
    for line in lines:
        print(line)
    print("COMPUTED %s" % computed)
    note = _score.explain(data["score"], computed)
    if note is not None:
        print("NOTE %s" % note)
    if computed >= _score.PASS_MARK:
        print("RESULT: ok %s" % computed)
        word = "ok"
        code = 0
    else:
        scores = _series(judged) + [computed]
        found = drive.judge_decision(scores, _score.PASS_MARK)
        if found["decision"] == "accept":
            print(
                "RESULT: accepted %s (beats the best earlier score %s after %d tries)"
                % (computed, max(scores[:-1]), len(scores))
            )
            word = "accepted"
            code = 0
        else:
            print("RESULT: fail judge %s" % computed)
            word = "fail"
            code = 1
            if len(scores) >= 6 and max(scores[-3:]) <= max(scores[:-3]):
                print(
                    "NOTE stall: 3 tries in a row with no new best score (best %s); judging goes on"
                    % max(scores[:-3])
                )
    history.append(
        {
            "try": n,
            "at": _utc_now(),
            "member": member_id,
            "ref": ref,
            "sha": sha,
            "prompt_sha1": prompt_sha1,
            "job": result.job_id,
            "model_score": data["score"],
            "computed": computed,
            "result": word,
            "doc_sha1": doc_sha1,
            **extra,
        }
    )
    try:
        if word in ("ok", "accepted"):
            _history.doc_copy(history_path, doc_sha1).write_bytes(doc_bytes)
        history_path.write_text(
            json.dumps(history, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    except OSError as exc:
        _error(exc)
        return 2
    return code
