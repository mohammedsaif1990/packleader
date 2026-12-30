"""Parse a raw model reply and compute the judge score."""

from __future__ import annotations

import json
import re

PENALTY = {
    "A": 3,
    "B": 2,
    "C": 1,
    "D": 2,
    "E": 3,
    "F": 3,
    "G": 3,
    "H": 1,
    "I": 2,
    "J": 1,
    "K": 0,
}
MINOR_CAP = 2
PASS_MARK = 8

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class ScoreError(ValueError):
    """Raised when a raw model reply cannot be scored."""


def compute(defects):
    """Score defects; return (score, lines) in input order."""
    total = 0
    minors_so_far = 0
    cap = 10
    lines = []
    for defect in defects:
        cat = defect.get("cat")
        sev = defect.get("sev")
        where = defect.get("where")
        problem = defect.get("problem")
        fix = defect.get("fix")
        penalty = PENALTY.get(cat, 1)
        if sev == "cosmetic":
            cost = 0
        elif sev == "blocking":
            cost = penalty + 1
            if cat == "A":
                cap = min(cap, 5)
            if cat == "G":
                cap = min(cap, 4)
        else:
            if cat == "K":
                cost = 0
            else:
                cost = max(1, penalty - 1)
            cost = min(cost, max(0, MINOR_CAP - minors_so_far))
            minors_so_far += cost
        total += cost
        lines.append(
            "- %s/%s (-%d) %s: %s => %s"
            % (cat, sev, cost, where, problem, fix)
        )
    final = max(1, min(cap, 10 - total))
    return (final, lines)


def explain(model_score, computed):
    """Explain why COMPUTED differs from the model score."""
    if model_score == computed:
        return None
    return (
        "COMPUTED differs from the model score: it is 10 minus the costs "
        "in brackets above (a cosmetic finding costs 0; a blocking A or G "
        "finding caps it at 5 or 4), and RESULT uses COMPUTED with pass "
        "mark %d" % PASS_MARK
    )


def parse(raw_text):
    """Parse the last JSON line of a raw model reply."""
    text = _ANSI_RE.sub("", raw_text)
    candidate = None
    for line in text.splitlines():
        if line.strip().startswith("{"):
            candidate = line.strip()
    if candidate is None:
        raise ScoreError("no JSON line found")
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ScoreError("invalid JSON: %s" % exc)
    if not isinstance(data, dict):
        raise ScoreError("top level must be an object")
    missing = [key for key in ("score", "reason", "defects") if key not in data]
    if missing:
        raise ScoreError("the answer has no %s" % " and no ".join(missing))
    score = data["score"]
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ScoreError("score must be a number")
    if not isinstance(data["reason"], str):
        raise ScoreError("reason must be a string")
    if not isinstance(data["defects"], list):
        raise ScoreError("defects must be a list")
    for defect in data["defects"]:
        if not isinstance(defect, dict):
            raise ScoreError("defect must be an object")
        for key in ("cat", "sev", "where", "problem", "fix"):
            if not isinstance(defect.get(key), str):
                raise ScoreError("defect %s must be a string" % key)
    return data
