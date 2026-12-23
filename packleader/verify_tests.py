"""Find tests that a round removed, for `pl verify` (BL-177)."""

from __future__ import annotations

import re
from collections import Counter

_SHOWN = 20
_NAME_MAX = 80

_MARKED = re.compile(
    r"^[ \t]*(?:@(?:[\w.]+\.)?(?:\w+Test|Test|TestFactory)\b|\[(?:Fact|Theory|Test|TestCase|TestMethod)\b|#\[(?:\w+::)*test\b)"
    r"(?:\"(?:[^\"\\]|\\.)*\"|[^\"]){0,600}?\b(?:fun|func|fn|void|Task|ValueTask)\s+(`[^`\n]+`|\w+)\s*[(<]",
    re.MULTILINE,
)
_FUNC = re.compile(r"^[ \t]*func[ \t]+([Tt]est\w*)[ \t]*[(\[]", re.MULTILINE)
_CALL = re.compile(
    r"^[ \t]*(?:it|test|testWidgets)(?:\.\w+)*?(?:\.each(?:\([\s\S]{0,2000}?\)|`[^`]*`))?"
    r"\(\s*(?:'((?:[^'\\\n]|\\.)+)'|\"((?:[^\"\\\n]|\\.)+)\"|`([^`]+)`)",
    re.MULTILINE,
)
_PY = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)[ \t]*\(", re.MULTILINE)
_RULES = {
    (".py",): (_PY,),
    (".go",): (_FUNC,),
    (".swift",): (_FUNC, _MARKED),
    (".kt", ".kts", ".java", ".groovy", ".rs", ".cs"): (_MARKED,),
    (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".dart"): (_CALL,),
}


def _rules(path):
    return next((rules for ends, rules in _RULES.items() if path.endswith(ends)), ())


def names(path, text) -> Counter:
    """Count the test names that `text`, the content of `path`, declares."""
    found = {}
    for rule in _rules(path):
        for match in rule.finditer(text):
            group = match.lastindex
            found[match.start(group)] = match.group(group).strip("`")
    return Counter(found.values())


def _listed(items):
    shown = ", ".join(item if len(item) <= _NAME_MAX else item[:_NAME_MAX] + "..." for item in items[:_SHOWN])
    return shown + (" and %d more" % (len(items) - _SHOWN) if len(items) > _SHOWN else "")


def lost_flags(brief_text, changed, old_text, new_text) -> list:
    """Return one flag for each file of `changed` (path to added lines, bytes) that lost tests.

    `old_text(path)` and `new_text(path)` give the content on the base and now, None when there is none.
    A test that another changed file gained counts as moved.
    """
    flags, lost, gained = [], {}, Counter()
    for path, (removed, added_lines) in sorted(changed.items()):
        if not _rules(path):
            continue
        if not removed:
            gained += names(path, b"\n".join(added_lines).decode("utf-8", errors="replace"))
            continue
        old = old_text(path)
        if old is None:
            flags.append("%s: cannot read this file at the base commit, so removed tests are not checked" % path)
            continue
        before, after = names(path, old), names(path, new_text(path) or "")
        lost[path] = before - after
        gained += after - before
    for path, gone in lost.items():
        moved = gone & gained
        gained -= moved
        gone -= moved
        if not gone:
            continue
        named = [name for name in gone if re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), brief_text)]
        silent = [name for name in gone if name not in named]
        parts = []
        if silent:
            parts.append("%d that the brief does not name: %s" % (len(silent), _listed(silent)))
        if named:
            parts.append("%d that the brief names: %s" % (len(named), _listed(named)))
        flags.append("%s: tests removed or renamed, %s" % (path, "; ".join(parts)))
    return flags
