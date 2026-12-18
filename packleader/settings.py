"""List pack settings with their values (BL-147a)."""

import json
import sys
from typing import NamedTuple

from . import config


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
    Setting("policy.auto_merge_when_clean", "bool", False, "merge a clean round without asking the owner"),
    Setting("policy.min_judge_score", "int", 8, "lowest judge score that passes (1 to 10)"),
    Setting("policy.max_review_fix_rounds", "int", 2, "most review-and-fix rounds before the owner is asked (0 to 10)"),
    Setting("policy.merged_card_state", "str", "REVIEW", "board state a merged card moves to"),
    Setting("policy.extra_stop_for", "list", [], "extra situations that always stop for the owner"),
    Setting("commit.trailer", "str", None, "line added to every commit message pl commit writes"),
)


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
