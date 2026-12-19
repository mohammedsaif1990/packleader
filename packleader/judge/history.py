"""Where the judge keeps the try history of one document."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

SCORED = ("ok", "fail", "accepted")
_NAME_HEX = 8


def state_name(root, document) -> str:
    """Return the name of the state folder of `document`.

    A document directly in `root` keeps its file stem. Any other document gets
    its stem, a dash and eight hex digits of its path, so two documents with
    one file name in two folders do not share their tries.
    """
    stem = Path(str(document)).stem
    doc = os.path.normcase(os.path.abspath(str(document)))
    base = os.path.normcase(os.path.abspath(str(root)))
    try:
        rel = os.path.relpath(doc, base)
    except ValueError:
        rel = doc
    rel = rel.replace(os.sep, "/")
    if "/" not in rel:
        return stem
    digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()
    return "%s-%s" % (stem, digest[:_NAME_HEX])


def state_dir(root, document) -> Path:
    """Return the state folder of `document`."""
    return Path(root) / ".packleader" / "judge" / state_name(root, document)


def history_file(root, document) -> Path:
    """Return the history file to read for `document`.

    It is `history.json` in `state_dir`. When that file does not exist, it is
    the file under the bare stem, where an earlier pl kept every document.
    """
    path = state_dir(root, document) / "history.json"
    if path.exists():
        return path
    stem = Path(str(document)).stem
    return Path(root) / ".packleader" / "judge" / stem / "history.json"


def doc_copy(history_path, doc_sha1) -> Path:
    """Return the file that keeps the judged text with this sha1, beside `history_path`."""
    return Path(history_path).parent / ("doc_%s.md" % doc_sha1)


def scored(history) -> list:
    """Return the entries of `history` that hold a judgement."""
    return [
        entry
        for entry in history
        if isinstance(entry, dict) and entry.get("result") in SCORED
    ]
