"""Scan a git repository for denylisted terms.

Public-repo gate: each hit is reported as a location plus the denylist
entry number. The term itself and the matched text are never printed,
because CI logs of a public repo are public.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path


NO_DENYLIST = (
    "privacy check: no usable denylist"
    " (set PACKLEADER_DENYLIST or pass --denylist); refusing to pass"
)

_BINARY_WINDOW = 8000


def _decode(data):
    """Decode scanned bytes; return ``None`` for binary."""
    if data[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
        return data.decode("utf-32", errors="replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if data[:3] == b"\xef\xbb\xbf":
        return data.decode("utf-8-sig", errors="replace")
    window = data[:_BINARY_WINDOW]
    if b"\x00" in window:
        if len(window) >= 4:
            pairs = len(window) // 2
            even = sum(1 for byte in window[0::2] if byte == 0)
            odd = sum(1 for byte in window[1::2] if byte == 0)
            if odd >= 0.9 * pairs and even <= 0.1 * pairs:
                return data.decode("utf-16-le", errors="replace")
            if even >= 0.9 * pairs and odd <= 0.1 * pairs:
                return data.decode("utf-16-be", errors="replace")
        return None
    return data.decode("utf-8", errors="replace")


def _build_parser():
    parser = argparse.ArgumentParser(
        description="Fail when tracked, staged, message or history text"
        " holds a denylisted term.",
    )
    parser.add_argument("--repo", default=".", help="repository to scan")
    parser.add_argument("--denylist", default=None, help="denylist file")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--tracked", action="store_true")
    group.add_argument("--staged", action="store_true")
    group.add_argument("--message", metavar="FILE", default=None)
    group.add_argument("--history", action="store_true")
    return parser


def _load_entries(source):
    """Read the denylist; return ``(entries, error)``."""
    try:
        with open(source, "rb") as handle:
            data = handle.read()
    except OSError:
        return ([], NO_DENYLIST)
    try:
        if data[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
            text = data.decode("utf-32")
        elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ([], "privacy check: denylist is not UTF-8 or UTF-16")
    entries = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("re:"):
            if line[3:].strip() == "":
                return (
                    [],
                    "privacy check: denylist line %d: empty regex" % number,
                )
            try:
                found = re.compile(line[3:], re.IGNORECASE)
            except re.error:
                return (
                    [],
                    "privacy check: denylist line %d: invalid regex" % number,
                )
            if found.search("") is not None:
                return (
                    [],
                    "privacy check: denylist line %d: regex matches the empty string"
                    % number,
                )
            entries.append((number, "re", found))
        else:
            entries.append((number, "sub", line))
    if not entries:
        return ([], NO_DENYLIST)
    return (entries, None)


def _match(text, entries):
    """Return the denylist line numbers matching ``text``."""
    lowered = text.lower()
    found = []
    for number, kind, payload in entries:
        if kind == "re":
            if payload.search(text):
                found.append(number)
        elif payload.lower() in lowered:
            found.append(number)
    return found


def _hit(where, entry):
    return "%s: denylist entry #%d matched" % (where, entry)


def _summary(entry_count, items, binary_skipped):
    return "privacy check: ok (%d entries, %d items scanned, %d binary skipped)" % (
        entry_count,
        items,
        binary_skipped,
    )


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo)] + list(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


class _GitFailed(Exception):
    def __init__(self, subcommand, code):
        super().__init__(subcommand, code)
        self.subcommand = subcommand
        self.code = code


def _git_ok(repo, *args):
    proc = _git(repo, *args)
    if proc.returncode != 0:
        subcommand = args[0] if args else "git"
        raise _GitFailed(subcommand, proc.returncode)
    return proc


def _toplevel(repo):
    proc = _git(repo, "rev-parse", "--show-toplevel")
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", errors="replace").strip()


def _finish(hits, entry_count, items, binary_skipped):
    for hit in hits:
        print(hit)
    if hits:
        return 1
    print(_summary(entry_count, items, binary_skipped))
    return 0


def _content_hits(names, bodies, entries, plain_where):
    """Scan one body per name; honour the path rule via ``plain_where``."""
    hits = []
    skipped = 0
    for index, (name, data) in enumerate(zip(names, bodies), start=1):
        path_entries = _match(name, entries)
        for entry in path_entries:
            hits.append(_hit("item #%d" % index, entry) + " (path)")
        if data is None:
            continue
        text = _decode(data)
        if text is None:
            skipped += 1
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for entry in _match(line, entries):
                if path_entries:
                    where = "item #%d:%d" % (index, number)
                else:
                    where = plain_where(name, number)
                hits.append(_hit(where, entry))
    return (hits, skipped)


def _split_zero(data):
    return [
        part.decode("utf-8", errors="replace") for part in data.split(b"\x00") if part
    ]


def _run_tracked(repo, top, entries):
    proc = _git_ok(top, "ls-files", "-z")
    names = _split_zero(proc.stdout)
    base = Path(top)
    bodies = []
    for name in names:
        try:
            bodies.append((base / name).read_bytes())
        except OSError:
            if (base / name).is_dir():
                bodies.append(None)
            else:
                shown = _git_ok(top, "show", ":" + name)
                bodies.append(shown.stdout)
    hits, skipped = _content_hits(
        names, bodies, entries, lambda name, number: "%s:%d" % (name, number)
    )
    return _finish(hits, len(entries), sum(1 for b in bodies if b is not None), skipped)


def _run_staged(repo, entries):
    proc = _git_ok(repo, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")
    names = _split_zero(proc.stdout)
    bodies = []
    for name in names:
        shown = _git_ok(repo, "show", ":" + name)
        bodies.append(shown.stdout)
    hits, skipped = _content_hits(
        names,
        bodies,
        entries,
        lambda name, number: "staged %s:%d" % (name, number),
    )
    return _finish(hits, len(entries), len(names), skipped)


def _run_message(path, entries):
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        print(
            "privacy check: cannot read message file: %s" % exc, file=sys.stderr
        )
        return 2
    text = _decode(data)
    if text is None:
        text = data.decode("utf-8", errors="replace")
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        for entry in _match(line, entries):
            hits.append(_hit("message:%d" % number, entry))
    return _finish(hits, len(entries), 1, 0)


def _run_history(repo, entries):
    proc = _git_ok(repo, "rev-list", "--all")
    commits = proc.stdout.decode("utf-8", errors="replace").split()
    hits = []
    order = 0
    for sha in commits:
        order += 1
        short = sha[:7]
        shown = _git_ok(repo, "show", "-s", "--format=%B", sha)
        text = shown.stdout.decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            for entry in _match(line, entries):
                hits.append(_hit("commit %s message:%d" % (short, number), entry))
        who = _git_ok(repo, "show", "-s", "--format=%an%n%ae%n%cn%n%ce", sha)
        fields = who.stdout.decode("utf-8", errors="replace").splitlines()
        while len(fields) < 4:
            fields.append("")
        for value in fields[:2]:
            for entry in _match(value, entries):
                hits.append(_hit("commit %s author" % short, entry))
        for value in fields[2:4]:
            for entry in _match(value, entries):
                hits.append(_hit("commit %s committer" % short, entry))
    objects = _git_ok(repo, "rev-list", "--all", "--objects")
    blobs = []
    for raw_line in objects.stdout.split(b"\n"):
        if not raw_line:
            continue
        sha_part, sep, path_part = raw_line.partition(b" ")
        sha = sha_part.decode("ascii", errors="replace")
        path = path_part.decode("utf-8", errors="replace") if sep else ""
        kind = _git_ok(repo, "cat-file", "-t", sha)
        if kind.stdout.decode("utf-8", errors="replace").strip() != "blob":
            continue
        blobs.append((sha, path))
    bodies = []
    for sha, _path in blobs:
        content = _git_ok(repo, "cat-file", "-p", sha)
        bodies.append(content.stdout)
    blob_hits = []
    skipped = 0
    for position, ((sha, path), data) in enumerate(zip(blobs, bodies), start=1):
        index = len(commits) + position
        short = sha[:7]
        path_entries = _match(path, entries)
        for entry in path_entries:
            blob_hits.append(_hit("item #%d" % index, entry) + " (path)")
        if data is None:
            continue
        text = _decode(data)
        if text is None:
            skipped += 1
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for entry in _match(line, entries):
                if path_entries:
                    where = "item #%d:%d" % (index, number)
                else:
                    where = "blob %s %s:%d" % (short, path, number)
                blob_hits.append(_hit(where, entry))
    hits.extend(blob_hits)
    return _finish(hits, len(entries), order + len(blobs), skipped)


def main(argv=None):
    """Run the privacy check; return the process exit code."""
    args = _build_parser().parse_args(argv)
    source = args.denylist or os.environ.get("PACKLEADER_DENYLIST")
    if not source:
        print(NO_DENYLIST, file=sys.stderr)
        return 2
    entries, error = _load_entries(source)
    if error is not None:
        print(error, file=sys.stderr)
        return 2
    if args.message is not None:
        return _run_message(args.message, entries)
    top = _toplevel(args.repo)
    if top is None:
        print(
            "privacy check: not a git repository: %s" % args.repo, file=sys.stderr
        )
        return 2
    try:
        if args.tracked:
            return _run_tracked(args.repo, top, entries)
        if args.staged:
            return _run_staged(args.repo, entries)
        return _run_history(args.repo, entries)
    except _GitFailed as exc:
        print(
            "privacy check: git %s failed (exit %s)"
            % (exc.subcommand, exc.code),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
