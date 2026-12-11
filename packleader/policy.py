"""Auto-merge policy (`[policy]` in product.toml)."""

from __future__ import annotations

import sys

from . import config

STOP_FOR = (
    "a database schema change or migration",
    "a database write",
    "a deploy (a merge is not a deploy)",
    "an unresolved Major finding in a high-risk domain",
    "a judge score under the minimum after 3 tries",
    "a test failure not proven pre-existing on the base",
)


def effective(data) -> dict:
    """Return the effective policy for a validated config dict."""
    table = data.get("policy") if isinstance(data, dict) else None
    if not isinstance(table, dict):
        table = {}
    auto = table.get("auto_merge_when_clean", False)
    score = table.get("min_judge_score", 8)
    rounds = table.get("max_review_fix_rounds", 2)
    state = table.get("merged_card_state", "REVIEW")
    if isinstance(state, str):
        state = state.strip()
    extra = table.get("extra_stop_for", [])
    stops = list(STOP_FOR)
    if isinstance(extra, list):
        for item in extra:
            if not isinstance(item, str):
                continue
            text = item.strip()
            if text and text not in stops:
                stops.append(text)
    return {
        "auto_merge_when_clean": auto,
        "min_judge_score": score,
        "max_review_fix_rounds": rounds,
        "merged_card_state": state,
        "stop_for": stops,
    }


def show(root=".") -> int:
    """Print the effective policy for the pack at ``root``."""
    loaded = config.load(root)
    for warning in loaded.warnings:
        print("packleader: warning: %s" % warning, file=sys.stderr)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 2
    policy = effective(loaded.data)
    lines = []
    if policy["auto_merge_when_clean"]:
        lines.append("auto_merge_when_clean: on")
    else:
        lines.append("auto_merge_when_clean: off")
    lines.append("min_judge_score: %s" % policy["min_judge_score"])
    lines.append("max_review_fix_rounds: %s" % policy["max_review_fix_rounds"])
    lines.append("merged_card_state: %s" % policy["merged_card_state"])
    lines.append("stop_for:")
    for item in policy["stop_for"]:
        lines.append("- %s" % item)
    if policy["auto_merge_when_clean"]:
        lines.append(
            "clean: judge score at least %s, diff verified, gates and tests green "
            "(failures proven pre-existing on the base), review with no Critical "
            "or Major finding and at most %s review-driven fix rounds"
            % (policy["min_judge_score"], policy["max_review_fix_rounds"])
        )
        lines.append(
            "action: when the round is clean, open the MR and merge it without "
            "asking the owner, then report; stop and ask the owner for any "
            "stop_for item; a merged card goes to %s"
            % policy["merged_card_state"]
        )
    else:
        lines.append("action: ask the owner before opening or merging an MR")
    print("\n".join(lines))
    return 0
