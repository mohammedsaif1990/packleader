"""Auto-merge policy (`[policy]` in product.toml)."""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

from . import config

LEFTOVERS = (
    "Leftovers your tools rebuild are yours to clear: a lock file no running process holds, a cache,"
    " build output, temporary files."
)

STOP_FOR = (
    "a database schema change or migration",
    "a database write",
    "a deploy (a merge is not a deploy)",
    "an unresolved Major finding in a high-risk domain",
    "a test failure not proven pre-existing on the base",
)


def user_auto_merge() -> bool | None:
    """Return the user-level auto-merge default, or None when absent."""
    try:
        raw = os.environ.get("PACKLEADER_USER_POLICY")
        if raw:
            path = Path(raw)
        else:
            path = Path.home() / ".packleader" / "policy.toml"
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        if not isinstance(data, dict):
            return None
        table = data.get("policy")
        if not isinstance(table, dict):
            return None
        if "auto_merge_when_clean" not in table:
            return None
        value = table["auto_merge_when_clean"]
        if isinstance(value, bool):
            return value
        return None
    except Exception:
        return None


def effective(data, user_auto=None) -> dict:
    """Return the effective policy for a validated config dict."""
    table = data.get("policy") if isinstance(data, dict) else None
    if not isinstance(table, dict):
        table = {}
    if "auto_merge_when_clean" in table:
        auto = table["auto_merge_when_clean"]
    elif isinstance(user_auto, bool):
        auto = user_auto
    else:
        auto = False
    score = table.get("min_judge_score", 8)
    rounds = table.get("max_review_fix_rounds")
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
    if "auto_push_when_clean" in table:
        push_auto = table["auto_push_when_clean"]
    else:
        push_auto = False
    return {
        "auto_merge_when_clean": auto,
        "auto_push_when_clean": push_auto,
        "min_judge_score": score,
        "max_review_fix_rounds": rounds,
        "merged_card_state": state,
        "stop_for": stops,
    }


def _other_checkout(root, user_auto, policy) -> str:
    """A note when the main checkout's product.toml gives another policy than this worktree's, else ""."""
    from . import worktree
    here = os.path.abspath(str(root))
    main = worktree.main_folder(here)
    if os.path.normcase(main) == os.path.normcase(here):
        return ""
    loaded = config.load(main)
    if loaded.errors:
        return ""
    there = effective(loaded.data, user_auto)
    differing = [key for key in policy if policy[key] != there[key]]
    if not differing:
        return ""
    return "note: the main checkout's %s differs in %s; this worktree's file was read" % (
        os.path.abspath(loaded.path), ", ".join(differing),
    )


def show(root=".") -> int:
    """Print the effective policy for the pack at ``root``."""
    loaded = config.load(root)
    for warning in loaded.warnings:
        print("packleader: warning: %s" % warning, file=sys.stderr)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 2
    user_auto = user_auto_merge()
    policy = effective(loaded.data, user_auto)
    lines = []
    table = loaded.data.get("policy") if isinstance(loaded.data, dict) else None
    has_key = isinstance(table, dict) and "auto_merge_when_clean" in table
    use_suffix = (not has_key) and isinstance(user_auto, bool)
    if policy["auto_merge_when_clean"]:
        if use_suffix:
            lines.append("auto_merge_when_clean: on (user default)")
        else:
            lines.append("auto_merge_when_clean: on")
    else:
        if use_suffix:
            lines.append("auto_merge_when_clean: off (user default)")
        else:
            lines.append("auto_merge_when_clean: off")
    lines.append("min_judge_score: %s" % policy["min_judge_score"])
    if policy["max_review_fix_rounds"] is None:
        lines.append("max_review_fix_rounds: unlimited")
    else:
        lines.append("max_review_fix_rounds: %s" % policy["max_review_fix_rounds"])
    lines.append("merged_card_state: %s" % policy["merged_card_state"])
    lines.append("stop_for:")
    for item in policy["stop_for"]:
        lines.append("- %s" % item)
    if policy["auto_merge_when_clean"]:
        if policy["max_review_fix_rounds"] is None:
            lines.append(
                "clean: judge score at least %s, diff verified, gates and tests green "
                "(failures proven pre-existing on the base), review with no Critical "
                "or Major finding and no cap on review-driven fix rounds"
                % (policy["min_judge_score"],)
            )
        else:
            lines.append(
                "clean: judge score at least %s, diff verified, gates and tests green "
                "(failures proven pre-existing on the base), review with no Critical "
                "or Major finding and at most %s review-driven fix rounds"
                % (policy["min_judge_score"], policy["max_review_fix_rounds"])
            )
        lines.append(
            "declined: a Critical or Major finding that you declined still counts, until "
            "a new review lists it under `suppressed` and no longer under `findings`; in a "
            "high-risk domain it stays unresolved, so ask the owner"
        )
        lines.append(
            "action: when the round is clean, open the MR and merge it without "
            "asking the owner, then report; stop and ask the owner for any "
            "stop_for item; a merged card goes to %s"
            % policy["merged_card_state"]
        )
    else:
        lines.append("action: ask the owner before opening or merging an MR")
    note = _other_checkout(root, user_auto, policy)
    if note:
        lines.append(note)
    lines.append("read from: %s" % os.path.abspath(loaded.path))
    print("\n".join(lines))
    return 0


def verdict(policy, facts) -> tuple[bool, list[str]]:
    """Decide AUTO-MERGE from the effective policy and driver-supplied facts."""
    if not policy.get("auto_merge_when_clean"):
        return (False, ["policy off"])
    reasons: list[str] = []
    if facts.get("judge_accepted") is not True and facts["judge_score"] < policy["min_judge_score"]:
        reasons.append("judge score under minimum")
    if not facts["diff_verified"]:
        reasons.append("diff not verified")
    if not facts["gates_green"] and not facts["failures_proven_preexisting"]:
        reasons.append("gates or tests not green")
    if facts["review_critical_or_major"] > 0:
        reasons.append("review has a Critical or Major finding")
    if policy["max_review_fix_rounds"] is not None and facts["review_fix_rounds"] > policy["max_review_fix_rounds"]:
        reasons.append("review fix rounds over maximum")
    stop_for = list(policy.get("stop_for", []))
    seen: set = set()
    distinct: list = []
    for item in facts["stops_hit"]:
        if item not in seen:
            seen.add(item)
            distinct.append(item)
    stop_set = set(stop_for)
    ordered = [s for s in stop_for if s in seen]
    ordered.extend(x for x in distinct if x not in stop_set)
    for item in ordered:
        reasons.append("stop: %s" % item)
    return (reasons == [], reasons)


def verdict_cli(root, facts) -> int:
    """Print the AUTO-MERGE verdict for ``facts``; return the exit code."""
    score = facts.get("judge_score")
    if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 10:
        print("packleader: error: --judge-score must be 1 to 10", file=sys.stderr)
        return 2
    tries = facts.get("judge_tries")
    if isinstance(tries, bool) or not isinstance(tries, int) or tries < 1:
        print("packleader: error: --judge-tries must be >= 1", file=sys.stderr)
        return 2
    major = facts.get("review_critical_or_major")
    if isinstance(major, bool) or not isinstance(major, int) or major < 0:
        print("packleader: error: --review-major must be >= 0", file=sys.stderr)
        return 2
    rounds = facts.get("review_fix_rounds")
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 0:
        print("packleader: error: --review-fix-rounds must be >= 0", file=sys.stderr)
        return 2
    raw_stops = facts.get("stops_hit", [])
    stripped = [s.strip() if isinstance(s, str) else s for s in raw_stops]
    for item in stripped:
        if not isinstance(item, str) or item == "":
            print("packleader: error: --stop must not be empty", file=sys.stderr)
            return 2
    loaded = config.load(root)
    for warning in loaded.warnings:
        print("packleader: warning: %s" % warning, file=sys.stderr)
    if loaded.errors:
        for error in loaded.errors:
            print("packleader: error: %s" % error, file=sys.stderr)
        return 2
    policy = effective(loaded.data, user_auto_merge())
    clean_facts = dict(facts)
    clean_facts["stops_hit"] = stripped
    clean_facts["judge_accepted"] = bool(facts.get("judge_accepted", False))
    ok, reasons = verdict(policy, clean_facts)
    if ok:
        print("AUTO-MERGE: yes")
        return 0
    print("AUTO-MERGE: no (%s)" % "; ".join(reasons))
    return 1
