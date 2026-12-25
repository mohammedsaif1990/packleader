"""Local member worktrees under ``<repo>-wt`` (B5a-1)."""

from __future__ import annotations

import os
import subprocess
import sys
from functools import partial
from pathlib import Path, PurePosixPath

from . import config
from . import remote_git
from .plan import NUMBERED_RE, SLUG_RE
from .product import Product

# `work_root` of a host is not a member's path: name the key that is.
_PATH_NEEDED = "member %s needs an absolute path on host %s: set [members.%s] path to one (~ is not expanded)"


def _error(msg):
    print("packleader: error: %s" % msg, file=sys.stderr)


def _left_behind(wt_path, slug, host_name, member, why):
    """Say that the worktree and branch exist on the host, then why the step failed."""
    cmd = "pl worktree remove %s" % slug
    if member:
        cmd += " --member %s" % member
    _error(
        "worktree %s and branch %s were created on host %s, but a later step failed: %s; "
        "remove the worktree with %s (the branch stays: delete it on the host)"
        % (wt_path, slug, host_name, why, cmd)
    )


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


def _submodule_values(git, tree, field, *where):
    """Return {submodule name: value} for one field of the submodules in a git config file."""
    text, _err = git(tree, "config", *where, "--get-regexp", r"^submodule\..*\.%s$" % field)
    pairs = [line.partition(".%s " % field) for line in (text or "").splitlines()]
    return {key[len("submodule."):]: value for key, _sep, value in pairs if key.startswith("submodule.")}


def _copied_from(git, tree, path, url, held, others):
    """Copy a submodule of tree from held or from a worktree in others; return the folder it came from, or None.

    git takes no shallow folder as a --reference, and another worktree may be removed, so this copies all. The address
    stays url: only this call reads the folder in its place. A worktree without the commit is taken out of others.
    """
    commit, _err = git(tree, "rev-parse", "HEAD:" + path)
    if commit is None:
        return None
    for source, other in [(held, None)] + [(other / path, other) for other in others]:
        there, _err = git(source, "cat-file", "-e", commit)
        if there is None:
            if other is not None:
                others.remove(other)
            continue
        done, _err = git(
            tree, "-c", "protocol.file.allow=always", "-c", "url.%s.insteadOf=%s" % (source.as_posix(), url),
            "submodule", "update", "--", path,
        )
        if done is not None:
            return source
    return None


def _near_submodules(git, tree, modules, others):
    """Fill the submodules of tree from the copies in modules (the main checkout's) or in others (all worktrees).

    git(repo, *args) runs git where the tree is: here, or on a member's host. The caller still runs
    the plain update, which does what is left. Prints one line for each submodule.
    """
    others = list(others)
    paths = _submodule_values(git, tree, "path", "--file", ".gitmodules")
    if not paths:
        return
    git(tree, "submodule", "init")
    urls = _submodule_values(git, tree, "url")
    for name, path in paths.items():
        if name not in urls:
            continue
        held = modules / name
        done, _err = git(tree, "submodule", "update", "--reference", str(held), "--", path)
        if done is None:
            held = _copied_from(git, tree, path, urls[name], held, others)
        if held is None:
            print("submodule %s: no copy to take it from, git fetches it from %s" % (path, urls[name]), flush=True)
            continue
        prefix, _err = git(tree / path, "rev-parse", "--show-prefix")
        if prefix == "":
            print("submodule %s: taken from %s" % (path, held), flush=True)
            _near_submodules(git, tree / path, held / "modules", [other / path for other in others])


def _only_here(git, tree):
    """The submodules of tree that hold a stash, or a commit that was made there and that no remote has."""
    found = []
    for path in _submodule_values(git, tree, "path", "--file", ".gitmodules").values():
        sub = tree / path
        prefix, _err = git(sub, "rev-parse", "--show-prefix")
        if prefix:
            continue
        stash, _err = git(sub, "stash", "list")
        new, _err = git(sub, "rev-list", "HEAD", "--branches", "--not", "--remotes")
        # a commit that a shallow copy fetched by its id is on no remote branch either; the log of HEAD tells them apart
        log, _err = git(sub, "log", "-g", "--format=%H %gs", "HEAD")
        moves = [line.partition(" ") for line in (log or "").splitlines()]
        made = {sha for sha, _sep, why in moves if not why.startswith(("checkout: ", "clone: ", "reset: "))}
        if stash is None or new is None or stash or (made.intersection(new.split()) if moves else new):
            found.append(path)
        found.extend("%s/%s" % (path, inner) for inner in _only_here(git, sub))
    return found


def _remove_tree(git, repo_dir, wt_path):
    """Remove a clean worktree; return git's (output, "") or (None, message).

    git refuses each worktree with a submodule, so that one goes with --force, after a look into its submodules:
    their commits and stashes lie in the worktree's own folder and go with it.
    """
    gone, err = git(repo_dir, "worktree", "remove", str(wt_path))
    if gone is not None or not _submodule_values(git, wt_path, "path", "--file", ".gitmodules"):
        return (gone, err)
    kept = _only_here(git, wt_path)
    if kept:
        return (None, "submodule %s of %s holds a stash or a commit that no remote has, and it would go with the worktree; "
                "push it, or give it up with git worktree remove --force" % (", ".join(kept), wt_path))
    return git(repo_dir, "worktree", "remove", "--force", str(wt_path))


def _norm_path(path):
    """Normalize for worktree comparison (same shape as judge/run.py)."""
    text = str(Path(path).resolve()).replace("\\", "/")
    if os.name == "nt":
        text = text.lower()
    return text


def _remote_paths(repo_dir):
    """Split a remote repo string into (norm, parent, name, wt_root)."""
    norm = str(repo_dir).replace("\\", "/")
    cut = norm.rfind("/")
    parent = norm[:cut]
    name = norm[cut + 1:]
    return (norm, parent, name, parent + "/" + name + "-wt")


def _load_member(root, member, allow_remote=False):
    """Load the pack and pick the member.

    Return ((repo_dir, member_id, entry), 0), or (None, 2) after printing.
    """
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return (None, 2)
    try:
        product = Product.from_config(loaded.data)
    except ValueError as exc:
        _error(exc)
        return (None, 2)
    if member is not None:
        if member not in product.members:
            _error("unknown member %s" % member)
            return (None, 2)
        member_id = member
    elif len(product.members) == 1:
        member_id = next(iter(product.members))
    else:
        _error(
            "--member is required (members: %s)"
            % ", ".join(product.members)
        )
        return (None, 2)
    entry = product.members[member_id]
    if entry.host != "local":
        if not allow_remote:
            _error(
                "member %s runs on host %s; worktrees on remote hosts come later"
                % (member_id, entry.host)
            )
            return (None, 2)
        host_entry = product.hosts.get(entry.host)
        if host_entry is None:
            _error("unknown host %s" % entry.host)
            return (None, 2)
        if not host_entry.ssh:
            _error("host %s has no ssh alias" % entry.host)
            return (None, 2)
        if not remote_git.is_abs(entry.path):
            _error(_PATH_NEEDED % (member_id, entry.host, member_id))
            return (None, 2)
        return ((entry.path, member_id, entry), 0)
    if entry.path:
        candidate = Path(entry.path)
        if candidate.is_absolute():
            repo_dir = str(candidate)
        else:
            repo_dir = str(Path(root) / candidate)
    else:
        repo_dir = str(root)
    return ((repo_dir, member_id, entry), 0)


def host_of(root, member):
    """Return ((host entry or None), code) for `member`."""
    loaded = config.load(root)
    if loaded.errors:
        for msg in loaded.errors:
            _error(msg)
        return (None, 2)
    try:
        product = Product.from_config(loaded.data)
    except ValueError as exc:
        _error(exc)
        return (None, 2)
    if member is not None:
        if member not in product.members:
            _error("unknown member %s" % member)
            return (None, 2)
        member_id = member
    elif len(product.members) == 1:
        member_id = next(iter(product.members))
    else:
        _error(
            "--member is required (members: %s)"
            % ", ".join(product.members)
        )
        return (None, 2)
    entry = product.members[member_id]
    if entry.host == "local":
        return (None, 0)
    host_entry = product.hosts.get(entry.host)
    if host_entry is None:
        _error("unknown host %s" % entry.host)
        return (None, 2)
    if not host_entry.ssh:
        _error("host %s has no ssh alias" % entry.host)
        return (None, 2)
    if not remote_git.is_abs(entry.path):
        _error(_PATH_NEEDED % (member_id, entry.host, member_id))
        return (None, 2)
    return (host_entry, 0)


def _remote_host(root, host_name):
    """Return the Host entry for a validated remote member."""
    loaded = config.load(root)
    product = Product.from_config(loaded.data)
    return product.hosts[host_name]


def _places(repo_dir):
    """Return (resolved repo dir, sibling `-wt` root) for a repo dir."""
    repo_resolved = Path(repo_dir).resolve()
    wt_root = repo_resolved.parent / (repo_resolved.name + "-wt")
    return (repo_resolved, wt_root)


def _main_checkout(repo_dir):
    """Return the main checkout when repo_dir is a linked worktree, else None."""
    out, _ = _git(
        repo_dir, "rev-parse", "--path-format=absolute", "--git-dir",
        "--git-common-dir",
    )
    if out is None:
        return None
    lines = out.splitlines()
    if len(lines) != 2:
        return None
    git_dir, common = lines[0], lines[1]
    if os.path.normcase(os.path.realpath(git_dir)) == os.path.normcase(
        os.path.realpath(common)
    ):
        return None
    if Path(common).name == ".git":
        return Path(common).resolve().parent
    return None


def main_folder(folder) -> str:
    """Return the folder of the main checkout that `folder` stands for.

    A folder in a linked worktree gives the same folder in the main checkout.
    Any other folder is returned as an absolute path.
    """
    folder = Path(os.path.abspath(str(folder)))
    for top in (folder, *folder.parents):
        # only a linked worktree or a submodule has a .git file
        if (top / ".git").exists():
            main = _main_checkout(folder) if (top / ".git").is_file() else None
            if main is not None:
                return str(main / folder.relative_to(top))
            break
    return str(folder)


def locate(root, slug, member=None):
    """Find the worktree `<wt_root>/<slug>` for `member`.

    Return `((wt_path, member_id), 0)`, or `(None, code)` after
    printing the error.
    """
    loaded, code = _load_member(root, member, allow_remote=True)
    if loaded is None:
        return (None, code)
    repo_dir, member_id, _entry = loaded
    if not SLUG_RE.match(slug):
        _error("slug must match ^[a-z0-9][a-z0-9-]{0,39}$")
        return (None, 2)
    if _entry.host != "local":
        _norm, _parent, _name, wt_root = _remote_paths(repo_dir)
        wt_path = wt_root + "/" + slug
        host = _remote_host(root, _entry.host)
        got, _err = remote_git.run_git(host, wt_path, "rev-parse", "--git-dir")
        if got is None:
            _error(
                "no worktree %s under %s (run pl worktree add %s)"
                % (slug, wt_root, slug)
            )
            return (None, 2)
        return ((wt_path, member_id), 0)
    _repo_resolved, wt_root = _places(repo_dir)
    wt_path = wt_root / slug
    if not (wt_path / ".git").exists():
        main = _main_checkout(repo_dir)
        if main is None:
            _error(
                "no worktree %s under %s (run pl worktree add %s)"
                % (slug, wt_root, slug)
            )
        else:
            _error(
                "no worktree %s under %s: %s is itself a worktree of %s; run pl from %s"
                % (slug, wt_root, _repo_resolved, main, main)
            )
        return (None, 2)
    return ((wt_path, member_id), 0)


def _porcelain_entries(text):
    """Split `git worktree list --porcelain` into (path, head, branch) rows."""
    entries = []
    path = None
    head = None
    branch = None
    for line in text.splitlines() + [""]:
        if line.startswith("worktree "):
            path = line[len("worktree "):]
            head = None
            branch = None
        elif line.startswith("HEAD "):
            head = line[len("HEAD "):].strip()
        elif line.startswith("branch "):
            branch = line[len("branch "):].strip()
        elif line == "":
            if path is not None:
                entries.append((path, head, branch))
            path = None
            head = None
            branch = None
    return entries


def _batch_dirs(root, slug):
    audit = Path(root) / "audit"
    if not audit.is_dir():
        return []
    try:
        children = list(audit.iterdir())
    except OSError:
        return []
    found = []
    for c in children:
        if not c.is_dir():
            continue
        hit = NUMBERED_RE.match(c.name)
        if not hit:
            continue
        if c.name.split("-", 1)[1] != slug:
            continue
        found.append((int(hit.group(1)), c.name))
    found.sort(key=lambda item: (item[0], item[1]))
    return [audit / name for _num, name in found]


def add(root, slug, member=None, base=None) -> int:
    """Add `<wt_root>/<slug>` on a new branch; return the exit code."""
    loaded, code = _load_member(root, member, allow_remote=True)
    if loaded is None:
        return code
    repo_dir, _member_id, entry = loaded
    if not SLUG_RE.match(slug):
        _error("slug must match ^[a-z0-9][a-z0-9-]{0,39}$")
        return 2
    if entry.host != "local":
        _norm, _parent, _name, wt_root = _remote_paths(repo_dir)
        wt_path = wt_root + "/" + slug
        host = _remote_host(root, entry.host)
        want = base if base is not None else entry.base
        remotes_text, _remotes_err = remote_git.run_git(host, repo_dir, "remote")
        if remotes_text is None:
            remotes = []
        else:
            remotes = [
                line.strip()
                for line in remotes_text.splitlines()
                if line.strip()
            ]
        if "/" in want:
            first = want.split("/", 1)[0]
            if first in remotes:
                fetched, fetch_err = remote_git.run_git(
                    host, repo_dir, "fetch", "--quiet", first
                )
                if fetched is None:
                    print(
                        "packleader: warning: could not fetch %s on host %s: %s; %s may be stale"
                        % (first, entry.host, fetch_err, want),
                        file=sys.stderr,
                    )
        sha, sha_err = remote_git.run_git(
            host, repo_dir, "rev-parse", "--verify", want + "^{commit}"
        )
        if sha is None:
            sha, sha_err = remote_git.run_git(
                host, repo_dir, "rev-parse", "--verify", want + "^{commit}"
            )
        if sha is None:
            if "/" not in want and "origin" in remotes:
                fetched, fetch_err = remote_git.run_git(
                    host, repo_dir, "fetch", "--quiet", "origin"
                )
                if fetched is None:
                    print(
                        "packleader: warning: could not fetch %s on host %s: %s; %s may be stale"
                        % ("origin", entry.host, fetch_err, want),
                        file=sys.stderr,
                    )
                found_sha, _found_err = remote_git.run_git(
                    host,
                    repo_dir,
                    "rev-parse",
                    "--verify",
                    "origin/" + want + "^{commit}",
                )
                if found_sha is not None:
                    old = want
                    want = "origin/" + old
                    sha = found_sha
                    print(
                        "no local %s on host %s; used origin/%s"
                        % (old, entry.host, old)
                    )
        if sha is None:
            _error("cannot resolve %s: %s" % (want, sha_err))
            return 2
        text, list_err = remote_git.run_git(
            host, repo_dir, "worktree", "list", "--porcelain"
        )
        if text is None:
            _error(list_err)
            return 1
        if host.os == "windows":
            want_cmp = wt_path.replace("\\", "/").lower()
            listed = any(
                p.replace("\\", "/").lower() == want_cmp
                for p, _head, _branch in _porcelain_entries(text)
            )
        else:
            listed = any(
                p == wt_path
                for p, _head, _branch in _porcelain_entries(text)
            )
        if listed:
            _error("%s exists" % wt_path)
            return 2
        found, _found_err = remote_git.run_git(
            host,
            repo_dir,
            "rev-parse",
            "--verify",
            "--quiet",
            "refs/heads/" + slug,
        )
        if found is not None:
            _error("branch %s exists" % slug)
            return 2
        added, add_err = remote_git.run_git(
            host, repo_dir, "worktree", "add", "-b", slug, wt_path, sha
        )
        if added is None:
            _error(add_err)
            return 1
        common, _err = remote_git.run_git(host, repo_dir, "rev-parse", "--git-common-dir")
        if common:
            common = common.splitlines()[-1]
            git_dir = common if remote_git.is_abs(common) else remote_git.join(repo_dir, common)
            _near_submodules(partial(remote_git.run_git, host), PurePosixPath(wt_path), PurePosixPath(git_dir) / "modules",
                             [PurePosixPath(p.replace("\\", "/")) for p, _head, _branch in _porcelain_entries(text)])
        subs, sub_err = remote_git.run_git(host, wt_path, "submodule", "update", "--init", "--recursive")
        if subs is None:
            print("packleader: warning: submodule init failed on host %s: %s; run git submodule update --init --recursive in %s there" % (entry.host, sub_err, wt_path), file=sys.stderr)
        run_dir = remote_git.join(wt_path, ".packleader/run")
        made, made_err = remote_git.mkdir(host, run_dir)
        if made is None:
            _left_behind(wt_path, slug, entry.host, member, made_err)
            return 2
        wrote, wrote_err = remote_git.write_ignore(host, wt_path)
        if wrote is None:
            _left_behind(wt_path, slug, entry.host, member, wrote_err)
            return 2
        print("worktree %s" % wt_path)
        print("branch %s from %s (%s)" % (slug, want, sha[:12]))
        print("host %s" % entry.host)
        for found in _batch_dirs(root, slug):
            print("batch %s" % found)
        return 0
    _repo_resolved, wt_root = _places(repo_dir)
    wt_path = wt_root / slug
    want = base if base is not None else entry.base
    sha, _sha_err = _git(repo_dir, "rev-parse", "--verify", want + "^{commit}")
    if sha is None:
        _error("cannot resolve %s" % want)
        return 2
    if wt_path.exists():
        _error("%s exists" % wt_path)
        return 2
    found, _found_err = _git(
        repo_dir, "rev-parse", "--verify", "--quiet", "refs/heads/" + slug
    )
    if found is not None:
        _error("branch %s exists" % slug)
        return 2
    added, add_err = _git(
        repo_dir, "worktree", "add", "-b", slug, str(wt_path), sha
    )
    if added is None:
        _error(add_err)
        return 1
    if (wt_path / ".gitmodules").is_file():
        common, _err = _git(repo_dir, "rev-parse", "--git-common-dir")
        if common is not None:
            text, _err = _git(repo_dir, "worktree", "list", "--porcelain")
            _near_submodules(_git, wt_path, Path(repo_dir) / common / "modules",
                             [Path(p) for p, _head, _branch in _porcelain_entries(text or "")])
        done, sub_err = _git(wt_path, "submodule", "update", "--init", "--recursive")
        if done is None:
            print("packleader: warning: submodule init failed: %s; run git submodule update --init --recursive in %s" % (sub_err, wt_path), file=sys.stderr)
    try:
        run_dir = wt_path / ".packleader" / "run"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / ".gitignore").write_text("*\n", encoding="utf-8")
    except OSError as exc:
        _error(exc)
        return 2
    print("worktree %s" % wt_path)
    print("branch %s from %s (%s)" % (slug, want, sha[:12]))
    for found in _batch_dirs(root, slug):
        print("batch %s" % found)
    return 0


def listing(root, member=None) -> int:
    """List worktrees directly under `<repo>-wt`; return the exit code."""
    loaded, code = _load_member(root, member, allow_remote=True)
    if loaded is None:
        return code
    repo_dir, _member_id, _entry = loaded
    if _entry.host != "local":
        _norm, _parent, _name, wt_root = _remote_paths(repo_dir)
        host = _remote_host(root, _entry.host)
        text, list_err = remote_git.run_git(
            host, repo_dir, "worktree", "list", "--porcelain"
        )
        if text is None:
            _error(list_err)
            return 1
        rows = []
        if host.os == "windows":
            wt_prefix = wt_root.replace("\\", "/").lower() + "/"
            for path, head, branch in _porcelain_entries(text):
                norm = path.replace("\\", "/").lower()
                if not norm.startswith(wt_prefix):
                    continue
                rest = norm[len(wt_prefix):]
                if not rest or "/" in rest:
                    continue
                if branch is not None and branch.startswith("refs/heads/"):
                    name = branch[len("refs/heads/"):]
                elif branch:
                    name = branch
                else:
                    name = "(detached)"
                rows.append((rest, name, (head or "")[:12], path))
        else:
            prefix = wt_root + "/"
            for path, head, branch in _porcelain_entries(text):
                if not path.startswith(prefix):
                    continue
                rest = path[len(prefix):]
                if not rest or "/" in rest:
                    continue
                if branch is not None and branch.startswith("refs/heads/"):
                    name = branch[len("refs/heads/"):]
                elif branch:
                    name = branch
                else:
                    name = "(detached)"
                rows.append((rest, name, (head or "")[:12], path))
        rows.sort(key=lambda row: row[0])
        if not rows:
            print("no worktrees under %s" % wt_root)
            return 0
        for slug, name, short, path in rows:
            print("%s %s %s %s" % (slug, name, short, path))
        return 0
    _repo_resolved, wt_root = _places(repo_dir)
    wt_norm = _norm_path(wt_root)
    text, list_err = _git(repo_dir, "worktree", "list", "--porcelain")
    if text is None:
        _error(list_err)
        return 1
    rows = []
    for path, head, branch in _porcelain_entries(text):
        norm = _norm_path(path)
        prefix = wt_norm + "/"
        if not norm.startswith(prefix):
            continue
        rest = norm[len(prefix):]
        if not rest or "/" in rest:
            continue
        if branch is not None and branch.startswith("refs/heads/"):
            name = branch[len("refs/heads/"):]
        elif branch:
            name = branch
        else:
            name = "(detached)"
        rows.append((rest, name, (head or "")[:12], path))
    rows.sort(key=lambda row: row[0])
    if not rows:
        print("no worktrees under %s" % wt_root)
        return 0
    for slug, name, short, path in rows:
        print("%s %s %s %s" % (slug, name, short, path))
    return 0


def remove(root, slug, member=None) -> int:
    """Remove `<wt_root>/<slug>` (keeping its branch); return the exit code."""
    loaded, code = _load_member(root, member, allow_remote=True)
    if loaded is None:
        return code
    repo_dir, _member_id, _entry = loaded
    if not SLUG_RE.match(slug):
        _error("slug must match ^[a-z0-9][a-z0-9-]{0,39}$")
        return 2
    if _entry.host != "local":
        _norm, _parent, _name, wt_root = _remote_paths(repo_dir)
        wt_path = wt_root + "/" + slug
        host = _remote_host(root, _entry.host)
        text, list_err = remote_git.run_git(
            host, repo_dir, "worktree", "list", "--porcelain"
        )
        if text is None:
            _error(list_err)
            return 1
        if host.os == "windows":
            want = wt_path.replace("\\", "/").lower()
            found = any(
                p.replace("\\", "/").lower() == want
                for p, _head, _branch in _porcelain_entries(text)
            )
        else:
            found = any(
                p == wt_path
                for p, _head, _branch in _porcelain_entries(text)
            )
        if not found:
            _error("no worktree %s under %s" % (slug, wt_root))
            return 2
        status, status_err = remote_git.run_git(
            host, wt_path, "status", "--porcelain", "--ignore-submodules=none"
        )
        if status is None:
            _error(status_err)
            return 1
        if status:
            _error(
                "worktree %s has changes; commit or discard them first" % slug
            )
            return 2
        gone, remove_err = _remove_tree(partial(remote_git.run_git, host), repo_dir, PurePosixPath(wt_path))
        if gone is None:
            _error(remove_err)
            return 1
        print("removed %s" % wt_path)
        print("branch %s kept" % slug)
        return 0
    _repo_resolved, wt_root = _places(repo_dir)
    wt_path = wt_root / slug
    text, list_err = _git(repo_dir, "worktree", "list", "--porcelain")
    if text is None:
        _error(list_err)
        return 1
    want = _norm_path(wt_path)
    found = any(
        _norm_path(path) == want
        for path, _head, _branch in _porcelain_entries(text)
    )
    if not found:
        _error("no worktree %s under %s" % (slug, wt_root))
        return 2
    status, status_err = _git(str(wt_path), "status", "--porcelain", "--ignore-submodules=none")
    if status is None:
        _error(status_err)
        return 1
    if status:
        _error(
            "worktree %s has changes; commit or discard them first" % slug
        )
        return 2
    gone, remove_err = _remove_tree(_git, repo_dir, wt_path)
    if gone is None:
        _error(remove_err)
        return 1
    print("removed %s" % wt_path)
    print("branch %s kept" % slug)
    return 0
