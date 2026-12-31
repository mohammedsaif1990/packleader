"""Pre-judge gate: cheap checks run before any judge call is spent."""

from __future__ import annotations

import fnmatch
import importlib.util
import re
import sys
from pathlib import Path

from . import cites as _cites
from .. import config as _config

DOCUMENT_MARKER = "## The document being scored"

INVENTORY_HEAD = re.compile(r"^##\s+Inventory\b")
DO_HEAD = re.compile(r"^##\s+Do\b")
TESTS_HEAD = re.compile(r"^##\s+Tests?\b")
ALSO_HEAD = re.compile(r"^##\s+Also\b")
SECTION_HEAD = re.compile(r"^##\s+")
SUB_HEAD = re.compile(r"^###\s+")
STEP_RE = re.compile(r"^(\d+)\. ")
DEFAULT_MAX_ITEMS = _config.JUDGE_MAX_ITEMS_DEFAULT

INVENTORY_NAMES = (
    "Functions changed",
    "Siblings",
    "Registration",
    "Edges",
    "Harness",
    "State readers",
    "Tests pinning today",
)

BULLET_START = re.compile(r"^- (?:\*\*)?(T\d+[a-z]?)\b")
# A list line about several tests, such as "- T1, T7 and T11 of a.py": a fact, not a test.
SEVERAL_TESTS = re.compile(r"^- (?:\*\*)?T\d+[a-z]?(?:\*\*)?(?:\s*[,/&-]\s*|\s+(?:and|or|to)\s+)(?:\*\*)?T\d")
LIST_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s")
DO_MENTION = re.compile(r"\(Do\s+\d")
# "Do" and the numbers after it: "Do 1", "Do 1, 3", "Do 1-3", "Do 1 to Do 3".
_DO_LIST = re.compile(r"\bDo\s+\d+(?:(?:\s*(?:,|-)\s*|\s+(?:and|to)\s+)(?:Do\s+)?\d+)*\b")
_DO_RANGE = re.compile(r"\b(\d+)(?:\s*-\s*|\s+to\s+)(?:Do\s+)?(\d+)\b")
_DO_RANGE_MAX = 50

POINTER_RE = re.compile(
    r"\b(same\s+(rule|way|check|logic|handling)\s+as"
    r"|as `[^`]+` does"
    r"|mirror(s|ing)? )",
    re.IGNORECASE,
)

OPEN_QUESTION_RE = re.compile(
    r"\b(TBD|find out which|not yet established|if none,? )",
    re.IGNORECASE,
)

CODE_SPAN_RE = re.compile(r"\x60([^\x60\s]+)\x60")
FILE_TOKEN_RE = re.compile(r"[A-Za-z0-9_./\\-]+\.[A-Za-z0-9]+")
TEST_ONLY_RE = re.compile(r"\btest[- ]only\b|\btests only\b", re.IGNORECASE)
UNICODE_ESCAPE_RE = re.compile(r"\\[u](?:[0-9A-Fa-f]{4}|\{[0-9A-Fa-f]+\})")
NOTE_LINES_MAX = 5
DEFAULT_TEST_GLOBS = (
    "tests/**",
    "test/**",
    "**/test_*.py",
    "**/*_test.*",
    "**/*Test.*",
    "**/*.test.*",
    "**/*.spec.*",
)


def document(text):
    """Return the scored part of a built prompt, else the whole text."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if DOCUMENT_MARKER in line:
            rest = lines[i + 1:]
            out = "\n".join(rest)
            if rest and text.endswith("\n"):
                out += "\n"
            return out
    return text


def _numbers(hit):
    first, last = int(hit.group(1)), int(hit.group(2))
    if not first < last <= first + _DO_RANGE_MAX:
        return hit.group(0)
    return ", ".join(str(num) for num in range(first, last + 1))


def spread_do(text):
    """The text with each range of Do numbers written out, so "Do 1-3" names 1, 2 and 3."""
    return _DO_LIST.sub(lambda hit: _DO_RANGE.sub(_numbers, hit.group(0)), text)


def _section(lines, head_re):
    """Return (start, end) for a ## section, or None when absent."""
    start = None
    for i, line in enumerate(lines):
        if head_re.match(line):
            start = i
            break
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if SECTION_HEAD.match(lines[j]):
            end = j
            break
    return (start, end)


def _is_filler(line):
    """Blank lines and table-rule lines carry no inventory content."""
    if line.strip() == "":
        return True
    return all(ch in "|-: \t" for ch in line)


def _inventory_bodies(seclines):
    """Map each known ### heading to its body lines."""
    pos = {}
    for idx, line in enumerate(seclines):
        if SUB_HEAD.match(line):
            for name in INVENTORY_NAMES:
                pat = r"^###\s+" + re.escape(name)
                if re.match(pat, line) and name not in pos:
                    pos[name] = idx
    bodies = {}
    for name, idx in pos.items():
        end = len(seclines)
        for j in range(idx + 1, len(seclines)):
            if SUB_HEAD.match(seclines[j]):
                end = j
                break
        bodies[name] = seclines[idx + 1:end]
    return pos, bodies


def _bullets(lines):
    """Collect (id, text) for every - T<n> or - **T<n> test bullet.

    A line about several tests counts only in the ## Tests section, or when there is none.
    """
    tests = _section(lines, TESTS_HEAD)
    starts = [
        i for i, line in enumerate(lines)
        if BULLET_START.match(line)
        and (tests is None or tests[0] < i < tests[1] or not SEVERAL_TESTS.match(line))
    ]
    out = []
    for i in starts:
        j = i + 1
        while j < len(lines):
            if BULLET_START.match(lines[j]):
                break
            if lines[j] != "" and not lines[j][0].isspace():
                break
            j += 1
        out.append((BULLET_START.match(lines[i]).group(1), "\n".join(lines[i:j])))
    return out


def _prose_lines(lines):
    """Return (line number, text) for the lines outside fenced code, with inline code spans removed."""
    fenced = _cites.fenced_lines(lines)
    out = []
    for i, line in enumerate(lines):
        if i in fenced:
            continue
        out.append((i + 1, re.sub(r"\x60[^\x60\n]*\x60", "", line)))
    return out


def _without_fences(doc):
    """Return doc with each line of fenced code replaced by one dot, so line numbers stay."""
    parts = doc.split("\n")
    for idx in _cites.fenced_lines(parts):
        parts[idx] = "."
    return "\n".join(parts)


def _is_test_file(token):
    """Return True when token names a test file by its folder or its name."""
    parts = token.replace("\\", "/").split("/")
    name = parts[-1]
    if any(p in ("tests", "test", "__tests__", "spec") for p in parts[:-1]):
        return True
    if name.startswith("test_"):
        return True
    if re.search(r"(_test|\.test|\.spec)\.[A-Za-z0-9]+$", name):
        return True
    return False


def matches_globs(path, globs):
    """True when `path` matches one glob, with the `**/` fallback."""
    for glob in globs:
        if fnmatch.fnmatchcase(path, glob):
            return True
        if glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]):
            return True
    return False


def member_globs(data, member=None):
    """Return the test_globs that product.toml sets for `member` (None: for any), else the default ones."""
    members = data.get("members")
    out = []
    for name, entry in (members if isinstance(members, dict) else {}).items():
        globs = entry.get("test_globs") if isinstance(entry, dict) else None
        if member not in (None, name) or not isinstance(globs, list):
            continue
        if all(isinstance(item, str) and item for item in globs):
            out.extend(globs)
    return out or list(DEFAULT_TEST_GLOBS)


def _only_guards(lines, bullets, roots, globs):
    """True when every test bullet is a guard on a test that exists and the brief changes no test file.

    `pl verify` fails such a round. A test file named outside ## Inventory and the bullets counts as
    changed, and so does one that a bullet names and no root holds; bullets that name none are let through.
    """
    texts = [" ".join(btext.split()).lower() for _, btext in bullets]
    if not texts or all("proven by gate " in low for low in texts):
        return False
    if not all("regression guard (passes on" in low or "red on base: none" in low for low in texts):
        return False

    def tests_in(text):
        found = (hit.replace("\\", "/") for hit in FILE_TOKEN_RE.findall(text))
        return [name for name in found if _is_test_file(name) or matches_globs(name, globs)]

    inv = _section(lines, INVENTORY_HEAD) or (0, 0)
    rest = "\n".join(lines[:inv[0]] + lines[inv[1]:])
    for _, btext in bullets:
        rest = rest.replace(btext, "")
    if tests_in(rest):
        return False
    named = [name for _, btext in bullets for name in tests_in(btext)]
    return bool(named) and all(any(Path(root, name).exists() for root in roots) for name in named)


def check(doc, roots, max_items=DEFAULT_MAX_ITEMS, disk_roots=(), own=(), globs=DEFAULT_TEST_GLOBS):
    """Return one plain-text problem per failed gate check, in order."""
    problems = []
    lines = doc.splitlines()
    inv = _section(lines, INVENTORY_HEAD)
    if inv is None:
        problems.append(
            'no "## Inventory" section (build it from greps before the design)'
        )
    else:
        seclines = lines[inv[0]:inv[1]]
        pos, bodies = _inventory_bodies(seclines)
        for name in INVENTORY_NAMES:
            if name not in pos:
                problems.append("Inventory lacks ### %s" % name)
            elif not any(not _is_filler(item) for item in bodies[name]):
                problems.append("Inventory ### %s is empty" % name)
        if "Functions changed" in pos:
            body = bodies["Functions changed"]
            if any(not _is_filler(item) for item in body):
                text = "\n".join(body)
                if (
                    "grep" not in text.lower()
                    and "count" not in text.lower()
                    and "N =" not in text
                    and re.search(r"\(\d+\)", text) is None
                    and re.search(r"\brg\b", text, re.IGNORECASE) is None
                    and re.search(r"\bhits?\b", text, re.IGNORECASE) is None
                ):
                    problems.append(
                        "Inventory ### Functions changed shows no grep or "
                        "count: callers must come from a grep, for example "
                        '- `f`: `grep -rn "f(" src`: 3 hits, the definition and 2 calls'
                    )
    bullets = _bullets(lines)
    for bid, btext in bullets:
        if "`" not in btext:
            problems.append(
                "test %s asserts no exact backticked literal" % bid
            )
        low = " ".join(btext.split()).lower()
        if (
            "red on base:" not in low
            and "regression guard (passes on base" not in low
            and "regression guard (passes on the base" not in low
        ):
            problems.append(
                'test %s has no "Red on base:" clause (a test that passes on base on purpose '
                'says "Regression guard (passes on base)" instead)' % bid
            )
    if _only_guards(lines, bullets, roots, globs):
        problems.append(
            "every test bullet is a guard on a test that exists, and no test file is named as changed: pl verify "
            "fails a round with test bullets and no changed test file; name the test file to change in ## Do, or "
            'take the bullets out and write "No test: Do N because ..."'
        )
    tests = _section(lines, TESTS_HEAD)
    if tests is not None:
        for i in range(tests[0] + 1, tests[1]):
            if (
                LIST_ITEM.match(lines[i])
                and DO_MENTION.search(lines[i])
                and not BULLET_START.match(lines[i])
            ):
                problems.append(
                    'line %d is not read as a test: a test bullet starts with "- T1" (or "- **T1")' % (i + 1)
                )
    prose = _without_fences(doc)
    for match in POINTER_RE.finditer(prose):
        num = prose.count("\n", 0, match.start()) + 1
        problems.append(
            'line %d: "%s" points at another rule instead of stating it; '
            "write the rule out" % (num, match.group(0))
        )
    done = _section(lines, DO_HEAD)
    if done is not None:
        steps = []
        for line in lines[done[0]:done[1]]:
            hit = STEP_RE.match(line)
            if hit:
                steps.append(hit.group(1))
        for num in steps:
            cover = re.compile(r"\(Do[^)]*\b" + num + r"\b[^)]*\)")
            seen = any(cover.search(spread_do(btext)) for _, btext in bullets)
            if not seen:
                note = re.compile(
                    r"^\s*(?:[-*]\s+)?(?:UNVERIFIED|No test)\s*:?\s*Do\b.*\b" + num + r"\b"
                )
                seen = any(note.search(spread_do(line)) for line in lines)
            if not seen:
                problems.append(
                    'Do %s has no test: name it "(Do %s)" in a test bullet, '
                    'or add "No test: Do %s because ..."' % (num, num, num)
                )
        if len(steps) > max_items:
            problems.append(
                "## Do has %d items, over the limit of %d "
                "(pl plan split-check checks the children): split this plan"
                % (len(steps), max_items)
            )
        files = []
        for line in lines[done[0]:done[1]]:
            for token in CODE_SPAN_RE.findall(line):
                if FILE_TOKEN_RE.fullmatch(token) is not None:
                    files.append(token)
        if files and all(_is_test_file(token) for token in files) and TEST_ONLY_RE.search(doc) is None:
            problems.append(
                '## Do changes only test files; if that is intended write "test-only round" in the brief, else add the Do item that changes the production code'
            )
    if any(ALSO_HEAD.match(line) for line in lines):
        problems.append('"## Also" section: rewrite the item in place')
    for num, text in _prose_lines(lines):
        hit = OPEN_QUESTION_RE.search(text)
        if hit:
            problems.append(
                'line %d: open question "%s" (TB-D / find out / if none-style wording): settle it before judging'
                % (num, hit.group(0).strip())
            )
    cite_problems, _ = _cites.scan(doc, roots, disk_roots, own)
    for item in cite_problems:
        problems.append("cite: " + item)
    return problems


def escapes(doc):
    """Return (line number, [Unicode escape, ...]) for each line of code in doc that is to be written with them."""
    lines = doc.splitlines()
    found = []
    in_hunk = False
    for idx in sorted(_cites.fenced_lines(lines)):
        text = lines[idx]
        if text.lstrip().startswith(("```", "~~~")):
            in_hunk = False
        elif text.startswith("@@ "):
            in_hunk = True
        here = UNICODE_ESCAPE_RE.findall(text)
        if here and not (in_hunk and text[:1] in (" ", "-")):
            found.append((idx + 1, here))
    return found


def notes(doc):
    """Return the lines to print beside a passed gate: things to know that are no problems."""
    found = [str(number) for number, _ in escapes(doc)]
    if not found:
        return []
    where = ", ".join(found[:NOTE_LINES_MAX])
    if len(found) > NOTE_LINES_MAX:
        where += " and %d more" % (len(found) - NOTE_LINES_MAX)
    return [
        "note: Unicode escapes in code at line %s: some implementers write the character "
        "in place of the escape; let the code build it from its number, or check "
        "these lines in the result" % where
    ]


def run_modules(doc, roots, paths, base):
    """Run project gate modules; return one plain-text problem per failure."""
    problems = []
    for index, path in enumerate(paths):
        label = "rule " + Path(path).name
        candidate = Path(path)
        if candidate.is_absolute():
            full = candidate
        else:
            full = Path(base) / path
        try:
            saved = sys.dont_write_bytecode
            sys.dont_write_bytecode = True
            try:
                spec = importlib.util.spec_from_file_location(
                    "pl_gate_module_%d" % index, str(full)
                )
                if spec is None or spec.loader is None:
                    raise ImportError("no loader for this file")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            finally:
                sys.dont_write_bytecode = saved
        except (Exception, SystemExit) as exc:
            text = " ".join(str(exc).split())
            problems.append(
                "%s: cannot load (%s: %s)"
                % (label, type(exc).__name__, text)
            )
            continue
        check = getattr(module, "check", None)
        if not callable(check):
            problems.append(
                "%s: no check(doc, roots) function" % label
            )
            continue
        try:
            result = check(doc, list(roots))
        except (Exception, SystemExit) as exc:
            text = " ".join(str(exc).split())
            problems.append(
                "%s: check raised %s: %s"
                % (label, type(exc).__name__, text)
            )
            continue
        if not isinstance(result, (list, tuple)) or any(
            not isinstance(item, str) for item in result
        ):
            problems.append(
                "%s: check must return a list of strings" % label
            )
            continue
        for item in result:
            problems.append("%s: %s" % (label, item))
    return problems
