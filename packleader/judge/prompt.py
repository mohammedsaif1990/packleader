"""Build the judge prompt from the pinned template."""

from __future__ import annotations

import re

from .template import PROMPT


class PromptError(ValueError):
    """Raised when the template holds an unknown placeholder."""


def build(document, source, repo_path, branch, sha, rules="", server_note="", parent_block=""):
    """Fill the pinned template once; braces inside values stay as written."""
    if rules == "":
        rules_text = "none beyond the repo's own instructions"
    else:
        rules_text = rules
    values = {
        "repo_path": repo_path,
        "branch": branch,
        "sha": sha,
        "server_note": server_note,
        "rules": rules_text,
        "source": source.strip(),
        "document": document.strip(),
        "parent_block": parent_block,
        "lines": "",
    }
    unknown = []

    def fill(match):
        name = match.group(1)
        if name in values:
            return values[name]
        if name not in unknown:
            unknown.append(name)
        return match.group(0)

    def filled():
        return re.sub(r"\{([a-z_]+)\}", fill, PROMPT).rstrip() + "\n"

    values["lines"] = str(filled().count("\n"))
    result = filled()
    if unknown:
        raise PromptError(
            "unknown placeholder(s): %s" % ", ".join(unknown)
        )
    return result


def parent_block(goal, constraints):
    """Render the fixed parent context block (ends with a blank line)."""
    if not constraints:
        constraints = "none stated"
    return (
        "## Fixed context: parent plan (not re-judged)\n"
        "Parent goal (fixed; do not score it or propose changes to it):\n"
        + goal
        + "\nParent constraints (fixed):\n"
        + constraints
        + "\nJudge the document only against this context:"
        " a document that contradicts it is a defect.\n\n"
    )
