"""Where the judge keeps the try history of one document."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

SCORED = ("ok", "fail", "accepted")
_NAME_HEX = 8


def _home(folder) -> str:
    # worktree imports plan, and plan imports this module
    from .. import worktree
    return worktree.main_folder(folder)


def state_name(root, document) -> str:
    """Return the name of the state folder of `document`.

    A document directly in `root` keeps its file stem. Any other document gets
    its stem, a dash and eight hex digits of its path, so two documents with
    one file name in two folders do not share their tries. The copies of a
    document in the linked worktrees of one checkout share one name.
    """
    stem = Path(str(document)).stem
    folder, name = os.path.split(os.path.abspath(str(document)))
    paths = (folder, os.path.abspath(str(root)))
    homes = (_home(paths[0]), _home(paths[1]))
    if homes != paths:
        homes = (os.path.realpath(homes[0]), os.path.realpath(homes[1]))
    doc = os.path.normcase(os.path.join(homes[0], name))
    base = os.path.normcase(homes[1])
    try:
        rel = os.path.relpath(doc, base)
    except ValueError:
        rel = doc
    rel = rel.replace(os.sep, "/")
    if "/" not in rel:
        return stem
    digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()
    return "%s-%s" % (stem, digest[:_NAME_HEX])


def store(root) -> Path:
    """Return the folder that keeps the tries of every document of `root`."""
    return Path(_home(root)) / ".packleader" / "judge"


def state_dir(root, document) -> Path:
    """Return the state folder of `document`."""
    return store(root) / state_name(root, document)


def history_file(root, document) -> Path:
    """Return the history file to read for `document`."""
    return state_dir(root, document) / "history.json"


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
