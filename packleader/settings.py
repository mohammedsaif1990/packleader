"""List pack settings with their values (BL-147a)."""

import json
import sys
from typing import NamedTuple

import copy
import os
import re
import tempfile
import tomllib

from . import config, fsreplace


class Setting(NamedTuple):
    key: str
    kind: str
    default: object
    text: str


SETTINGS = (
    Setting("judge.max_items", "int", config.JUDGE_MAX_ITEMS_DEFAULT, "most Do items a judged brief may hold (1 or more)"),
    Setting("judge.edit_lines", "int", config.JUDGE_EDIT_LINES_DEFAULT, "most lines of a judged brief that pl put lets change without a new judge try (0 or more)"),
    Setting("judge.rules", "list", [], "files whose rules every judged brief must follow"),
    Setting("judge.gate_modules", "list", [], "extra modules the brief gate runs"),
    Setting("verify.eol", "choice", "lf", "line endings pl verify checks: lf or off"),
    Setting("verify.scope", "choice", "flag", "how pl verify treats files outside the brief: flag or off"),
    Setting("verify.flag_keywords", "list", [], "words that make pl verify flag a changed line"),
    Setting("verify.red_timeout_s", "int", config.RED_TIMEOUT_S_DEFAULT, "seconds the red run of pl verify may take, waiting for a busy host included (1 or more)"),
    Setting("policy.auto_merge_when_clean", "bool", False, "merge a clean round without asking the owner"),
    Setting("policy.auto_push_when_clean", "bool", False, "push a clean item to origin without asking the owner"),
    Setting("policy.min_judge_score", "int", 8, "lowest judge score that passes (1 to 10)"),
    Setting("policy.max_review_fix_rounds", "int", None, "most review-and-fix rounds before the owner is asked (0 to 10); not set means no cap"),
    Setting("policy.merged_card_state", "str", "REVIEW", "board state a merged card moves to"),
    Setting("policy.extra_stop_for", "list", [], "extra situations that always stop for the owner"),
    Setting("commit.trailer", "str", None, "line added to every commit message pl commit writes"),
    Setting("nag.model", "choice", "off", "who reads a reply for a question the agent can decide: off (built-in checks) or gemini (Google gemini-decision-2, needs GEMINI_API_KEY)"),
    Setting("nag.scrub_file", "str", None, "file of words blanked out of a reply before it goes to the nag model"),
)

CHOICES = {"verify.eol": ("lf", "off"), "verify.scope": ("flag", "off"), "nag.model": ("off", "gemini")}


def find(key):
    for item in SETTINGS:
        if item.key == key:
            return item
    return None


def rows(data):
    out = []
    for item in SETTINGS:
        table, _, name = item.key.partition(".")
        stored = data.get(table)
        if isinstance(stored, dict) and name in stored:
            value = stored[name]
            source = "set"
        else:
            if isinstance(item.default, list):
                value = list(item.default)
            else:
                value = item.default
            source = "default"
        out.append({"key": item.key, "type": item.kind, "value": value, "source": source, "default": item.default, "description": item.text})
    return out


def render(value):
    if value is None:
        return "(none)"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return json.dumps(value)


def run_show(root, as_json):
    loaded = config.load(root)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps({"product": loaded.data.get("product"), "path": str(loaded.path), "settings": rows(loaded.data)}, indent=2))
        return 0
    print("product %s" % loaded.data.get("product"))
    print("file %s" % loaded.path)
    print("")
    for row in rows(loaded.data):
        print("%s = %s  (%s)" % (row["key"], render(row["value"]), row["source"]))
        print("    " + row["description"])
    return 0


def run_get(root, key, as_json):
    item = find(key)
    if item is None:
        print("packleader: error: unknown setting '%s' (pl config show lists the settings)" % key, file=sys.stderr)
        return 2
    loaded = config.load(root)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 1
    row = None
    for candidate in rows(loaded.data):
        if candidate["key"] == key:
            row = candidate
            break
    if as_json:
        print(json.dumps(row, indent=2))
    else:
        print(render(row["value"]))
    return 0


def parse_value(item, text):
    if item.kind == "int":
        if re.fullmatch(r"-?[0-9]+", text.strip()) is None:
            raise ValueError("%s: expected an integer" % item.key)
        return int(text.strip())
    if item.kind == "bool":
        lowered = text.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        raise ValueError("%s: expected true or false" % item.key)
    if item.kind == "choice":
        if text.strip() not in CHOICES[item.key]:
            raise ValueError("%s: expected one of %s" % (item.key, ", ".join(CHOICES[item.key])))
        return text.strip()
    if item.kind == "str":
        return text
    if item.kind == "list":
        if not text.strip():
            return []
        return [part.strip() for part in text.split(",")]
    raise ValueError("%s: unknown setting kind %s" % (item.key, item.kind))


def toml_literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(toml_literal(item) for item in value) + "]"
    raise ValueError("cannot write value of type %s" % type(value).__name__)


def edit_text(text, key, literal):
    table, _, name = key.partition(".")
    lines = text.splitlines(keepends=True)
    header_re = re.compile(r"^\s*\[\s*([^\[\]]*?)\s*\]\s*(#.*)?$")
    h = None
    for index, line in enumerate(lines):
        match = header_re.match(line)
        if match is not None and match.group(1) == table:
            h = index
            break
    if h is None:
        eol = "\r\n" if "\r\n" in text else "\n"
        out = text
        if out != "" and not out.endswith("\n"):
            out += eol
        if out != "":
            out += eol
        return out + "[%s]%s%s = %s%s" % (table, eol, name, literal, eol)
    any_re = re.compile(r"^\s*\[")
    end = len(lines)
    for index in range(h + 1, len(lines)):
        if any_re.match(lines[index]):
            end = index
            break
    key_re = re.compile(r"^\s*%s\s*=" % re.escape(name))
    i = None
    for index in range(h + 1, end):
        if key_re.match(lines[index]):
            i = index
            break
    if i is None:
        eol = "\r\n" if lines[h].endswith("\r\n") else "\n"
        if not lines[h].endswith("\n"):
            lines[h] = lines[h] + eol
        lines.insert(h + 1, "%s = %s%s" % (name, literal, eol))
        return "".join(lines)
    e = None
    for trial in range(i, end):
        try:
            tomllib.loads("".join(lines[i:trial + 1]))
        except tomllib.TOMLDecodeError:
            continue
        e = trial
        break
    if e is None:
        return None
    eol = "\r\n" if lines[i].endswith("\r\n") else "\n"
    return "".join(lines[:i] + ["%s = %s%s" % (name, literal, eol)] + lines[e + 1:])


def unset_text(text, key):
    table, _, name = key.partition(".")
    lines = text.splitlines(keepends=True)
    header_re = re.compile(r"^\s*\[\s*([^\[\]]*?)\s*\]\s*(#.*)?$")
    h = None
    for index, line in enumerate(lines):
        match = header_re.match(line)
        if match is not None and match.group(1) == table:
            h = index
            break
    if h is None:
        return text
    any_re = re.compile(r"^\s*\[")
    end = len(lines)
    for index in range(h + 1, len(lines)):
        if any_re.match(lines[index]):
            end = index
            break
    key_re = re.compile(r"^\s*%s\s*=" % re.escape(name))
    i = None
    for index in range(h + 1, end):
        if key_re.match(lines[index]):
            i = index
            break
    if i is None:
        return text
    e = None
    for trial in range(i, end):
        try:
            tomllib.loads("".join(lines[i:trial + 1]))
        except tomllib.TOMLDecodeError:
            continue
        e = trial
        break
    if e is None:
        return None
    return "".join(lines[:i] + lines[e + 1:])


def run_set(root, key, value, unset):
    item = find(key)
    if item is None:
        print("packleader: error: unknown setting '%s' (pl config show lists the settings)" % key, file=sys.stderr)
        return 2
    if unset and value is not None:
        print("packleader: error: give a value or --unset, not both", file=sys.stderr)
        return 2
    if not unset and value is None:
        print("packleader: error: give a value, or --unset to remove the setting", file=sys.stderr)
        return 2
    loaded = config.load(root)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 1
    if not unset:
        try:
            parsed = parse_value(item, value)
        except ValueError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
    path = loaded.path
    try:
        text = path.read_bytes().decode("utf-8")
    except OSError as exc:
        print("packleader: error: cannot read %s: %s" % (path, exc), file=sys.stderr)
        return 1
    if unset:
        new = unset_text(text, key)
    else:
        new = edit_text(text, key, toml_literal(parsed))
    if new is None:
        print("packleader: error: cannot edit %s in place (its layout is not one this command handles); edit the file by hand" % path, file=sys.stderr)
        return 1
    try:
        new_data = tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        print("packleader: error: cannot edit %s in place (its layout is not one this command handles); edit the file by hand" % path, file=sys.stderr)
        return 1
    expected = copy.deepcopy(loaded.data)
    table, _, name = key.partition(".")
    if unset:
        if isinstance(expected.get(table), dict):
            expected[table].pop(name, None)
    else:
        expected.setdefault(table, {})[name] = parsed
    if new_data != expected:
        print("packleader: error: cannot edit %s in place (its layout is not one this command handles); edit the file by hand" % path, file=sys.stderr)
        return 1
    errors, _warnings = config.validate(new_data)
    if errors:
        for error in errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 1
    if new == text:
        print("unchanged: %s" % key)
        return 0
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix="product-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(new.encode("utf-8"))
            fsreplace.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        print("packleader: error: cannot write %s: %s" % (path, exc), file=sys.stderr)
        return 1
    if unset:
        print("unset %s (default %s)" % (key, render(item.default)))
        return 0
    print("set %s = %s" % (key, render(parsed)))
    return 0
