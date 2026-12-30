"""Compare the code a brief gives in full with what the round wrote (BL-186)."""

from __future__ import annotations

import difflib
import re

from .judge import gate as _gate

MIN_LINES = 5
NEAR = 0.7
SHOWN = 3
_FENCE_RE = re.compile(r"^\s*(?:[-*+]\s+)?(`{3,}|~{3,})\s*([\w+-]*)")
_LEFT_OUT_RE = re.compile(r"\u2026|(?:^|\s)[+]?\.\.\.(?:\s|$)")
# A file name, or a line of the file named last: ":12", ":12-14", "line 12", "lines 12-14", "lines 12 to 14".
_SPOT_RE = re.compile(
    r"([\w./-]+\.[a-z]\w*)|(?::|\blines?\s+)(\d+)(?:\s*(?:-|to\b)\s*(\d+))?", re.IGNORECASE
)


def _blocks(lines) -> list:
    """The fenced and the indented blocks of a brief as (language, [(line number, text), ...]).

    An indented block starts after a blank line with a line at least 4 columns to the right
    and ends before the next line that stands further left.
    """
    blocks = []
    mark = None
    indented = False
    blank = True
    for number, line in enumerate(lines, 1):
        match = _FENCE_RE.match(line)
        if mark is None:
            if match:
                mark = match.group(1)
                blocks.append((match.group(2).lower(), []))
                indented = False
            elif not line.strip():
                blank = True
                continue
            elif line.startswith(("    ", "\t")) and (indented or blank):
                if not indented:
                    blocks.append(("", []))
                    indented = True
                blocks[-1][1].append((number, line))
            else:
                indented = False
            blank = False
        elif match and match.group(1).startswith(mark) and not match.group(2):
            mark = None
        else:
            blocks[-1][1].append((number, line))
    return blocks


def _hunks(block) -> list:
    """The new side of each hunk of a diff, from its first changed line to its last (BL-215).

    The lines kept between two changes belong to it: a copy that drops one of them is a slip too.
    """
    column = min(len(line) - len(line.lstrip()) for _, line in block if line.lstrip().startswith("@@ "))
    hunks = []
    hunk = None
    for at, (number, line) in enumerate(block):
        body = line[column:]
        header = body.startswith("--- ") and at + 1 < len(block) and block[at + 1][1][column:].startswith("+++ ")
        if body.startswith("\\"):  # "\\ No newline at end of file"
            continue
        if body.startswith("@@ "):
            hunk = []
            hunks.append(hunk)
        elif header or body[:1] not in ("", " ", "+", "-"):
            hunk = None
        elif hunk is not None:
            hunk.append((number, body[:1], body[1:].strip()))
    runs = []
    for hunk in hunks:
        changes = [at for at, (_, mark, _) in enumerate(hunk) if mark in ("+", "-")]
        if not changes:
            continue
        runs.append([])
        for number, mark, text in hunk[changes[0]:changes[-1] + 1]:
            if _LEFT_OUT_RE.search(text):
                runs.append([])
            elif mark != "-":
                runs[-1].append((number, text))
    return runs


def _runs(language, block) -> list:
    """The parts of a block that stand in one piece.

    A diff with hunk headers gives each hunk's new side, one without them its added lines only.
    """
    is_diff = language in ("diff", "patch") or any(
        line.strip().startswith(("@@ ", "+++ ")) for _, line in block
    )
    if is_diff and any(line.lstrip().startswith("@@ ") for _, line in block):
        return _hunks(block)
    runs = [[]]
    for number, line in block:
        text = line.strip()
        added = text.startswith("+") and not text.startswith("+++")
        if _LEFT_OUT_RE.search(line) or (is_diff and not added):
            runs.append([])
        else:
            runs[-1].append((number, text[1:].strip() if is_diff else text))
    return runs


def given_blocks(brief_text) -> list:
    """Every block of at least MIN_LINES code lines that the brief gives, as [(line number, stripped text), ...].

    A line with an ellipsis stands for code that the brief leaves out; it ends a block.
    """
    found = []
    for language, block in _blocks(brief_text.splitlines()):
        for run in _runs(language, block):
            kept = [(number, text) for number, text in run if text]
            if len(kept) >= MIN_LINES:
                found.append(kept)
    return found


def _code(text) -> list:
    """The stripped lines of a text that are not blank."""
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def _holds(lines, texts) -> bool:
    """True when the lines hold the texts in one piece."""
    size = len(texts)
    return any(
        lines[at] == texts[0] and lines[at:at + size] == texts
        for at in range(len(lines) - size + 1)
    )


def _missing(lines, block) -> list | None:
    """The entries of a block that the lines lack, or None when the block is not nearly there."""
    texts = [text for _, text in block]
    need = NEAR * len(texts)
    present = set(lines)
    if sum(text in present for text in texts) < need:
        return None
    same = set()
    for piece in difflib.SequenceMatcher(None, lines, texts, autojunk=False).get_matching_blocks():
        same.update(range(piece.b, piece.b + piece.size))
    if len(same) < need:
        return None
    return [entry for at, entry in enumerate(block) if at not in same]


def flags(brief_text, paths, now, base) -> list:
    """One flag for each block of the brief that a changed file holds almost, but not exactly.

    `now(path)` and `base(path)` give a file's text after and before the round, or None.
    `base` is asked only for a file that nearly holds a block: when the file held the block
    before the round, the brief quotes old code there and nothing is flagged.
    """
    blocks = given_blocks(brief_text)
    if not blocks:
        return []
    files = [(path, _code(now(path))) for path in paths]
    found = []
    for block in blocks:
        texts = [text for _, text in block]
        if any(_holds(lines, texts) for _, lines in files):
            continue
        near = [(path, _missing(lines, block)) for path, lines in files]
        near = [(path, missing) for path, missing in near if missing is not None]
        if not near or any(_holds(_code(base(path)), texts) for path, _ in near):
            continue
        path, missing = min(near, key=lambda item: len(item[1]))
        if not missing:
            found.append(
                "%s: not as the brief gives it: other lines stand between the %d lines of the block at brief line %d"
                % (path, len(texts), block[0][0])
            )
            continue
        shown = "; ".join("line %d `%s`" % (number, text[:80]) for number, text in missing[:SHOWN])
        if len(missing) > SHOWN:
            shown += " and %d more" % (len(missing) - SHOWN)
        found.append(
            "%s: not as the brief gives it: %d of %d lines of the block at brief line %d differ: %s"
            % (path, len(missing), len(texts), block[0][0], shown)
        )
    return found


def lost_escapes(brief_text, paths, now) -> list:
    """One flag for each Unicode escape in the brief's code that no changed file holds (BL-255).

    `now(path)` gives a file's text after the round, or None.
    """
    wanted = {}
    for number, found in _gate.escapes(brief_text):
        for escape in found:
            wanted.setdefault(escape.lower(), (number, escape))
    if not wanted:
        return []
    written = "\n".join(now(path) or "" for path in paths).lower()
    return [
        "brief line %d: no changed file holds the escape %s; the implementer may have written another character in its place"
        % wanted[key] for key in wanted if key not in written
    ]


def _deleted(brief_text) -> list:
    """The files that a diff in the brief deletes."""
    found = []
    old = None
    for line in brief_text.splitlines():
        text = line.strip()
        if old and text == "+++ /dev/null":
            found.append(old[2:] if old.startswith("a/") else old)
        old = text[4:].split("\t")[0].strip() if text.startswith("--- ") else None
    return found


def not_deleted(brief_text, paths, now, base) -> tuple:
    """(what stops the round, flags): files the brief deletes that are still there, and files left empty (BL-266).

    An implementer that cannot delete a file leaves it empty instead.
    """
    gone = _deleted(brief_text)
    fails = [
        "%s: the brief deletes this file, but it is still there%s; delete it in the worktree" % (path, "" if text else ", empty")
        for path, text in ((path, now(path)) for path in gone) if text is not None
    ]
    flags = [
        "%s: left empty, though it had content before; delete it if the brief removes it" % path
        for path in paths if path not in gone and now(path) == "" and (base(path) or "").strip()
    ]
    return fails, flags


def _spots(text) -> list:
    """Return (file, first, last) for every line or range of lines that a brief names."""
    found = []
    name = None
    for match in _SPOT_RE.finditer(text):
        if match.group(1):
            name = match.group(1)
            while name.startswith("./"):
                name = name[2:]
        elif name:
            first = int(match.group(2))
            last = int(match.group(3) or first)
            found.append((name, min(first, last), max(first, last)))
    return found


def beside(brief_text, changed, hunks, base) -> list:
    """One flag for each change that takes a line away next to the lines the brief names (BL-250).

    `changed` and `hunks` are what verify read from the diff; `base(path)` gives a file's text before
    the round, or None. A line that the change writes again, or that the brief quotes, is no slip.
    """
    text = brief_text.replace("\\", "/")
    spots = _spots(text)
    found = []
    for path in sorted(hunks):
        entry = changed.get(path)
        if entry is None or entry["binary"]:
            continue
        named = set()
        for name, first, last in spots:
            if path == name or path.endswith("/" + name):
                named.update(range(first, min(last, first + 5000) + 1))
        old = None
        for start, count in hunks[path]:
            gone = range(start, start + count)
            extra = [number for number in gone if number not in named]
            if not extra or len(extra) == len(gone):
                continue
            if old is None:
                old = (base(path) or "").split("\n")
                kept = {line.decode("utf-8", errors="replace").strip() for line in entry["added_lines"]}
            if len(gone) >= len(old) - 1:  # the whole file went
                continue
            lines = [(number, old[number - 1].strip()) for number in extra if number <= len(old)]
            lines = [(number, line) for number, line in lines if line and line not in kept and line not in brief_text]
            if lines:
                shown = "; ".join("line %d `%s`" % (number, line[:80]) for number, line in lines[:SHOWN])
                if len(lines) > SHOWN:
                    shown += " and %d more" % (len(lines) - SHOWN)
                found.append("%s: removed next to the lines the brief names, and not quoted there: %s" % (path, shown))
    return found
