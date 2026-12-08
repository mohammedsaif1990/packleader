"""Build the judge prompt from the pinned template."""

from __future__ import annotations

import re

from .template import PROMPT


class PromptError(ValueError):
    """Raised when the template holds an unknown placeholder."""


def build(document, source, repo_path, branch, sha, rules="", server_note=""):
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
    }
    unknown = []

    def fill(match):
        name = match.group(1)
        if name in values:
            return values[name]
        if name not in unknown:
            unknown.append(name)
        return match.group(0)

    result = re.sub(r"\{([a-z_]+)\}", fill, PROMPT)
    if unknown:
        raise PromptError(
            "unknown placeholder(s): %s" % ", ".join(unknown)
        )
    return result.rstrip() + "\n"
