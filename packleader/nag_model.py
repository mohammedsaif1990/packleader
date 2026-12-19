"""Ask Google's gemini-decision-2 whether a reply asks the owner something the agent can decide (BL-149)."""

from __future__ import annotations

import json
import os
import re
import urllib.request

from . import config, policy


URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
MODEL = "gemini-decision-2"
THRESHOLD = 0.5
TIMEOUT_S = 3
TAIL_CHARS = 2000
KEY_ENV = "GEMINI_API_KEY"
MODEL_ENV = "PACKLEADER_NAG_MODEL"
QUESTION_NAME = "self_ask"
QUESTION = (
    "Read the whole reply, including closing 'Done / Ongoing / Left' lines and bullet lists. "
    "List every place where the writer asks or waits for the reader to choose, confirm, approve, "
    "or say whether to continue (for example 'your call', 'want me to', 'shall I', 'confirm', "
    "'let me know', 'needs your go', 'which option', 'decision on X'). "
    "A statement such as 'Decided: X' or 'I will do X unless you say otherwise' is not an ask. "
    "Owner-only asks are: a git push, merge, release, tag, deploy or publish; "
    "deleting or overwriting data; spending money or choosing a paid plan; "
    "installing, downloading or upgrading a tool; a password, key, one-time code, login or access; "
    "changing global settings, config files or the writer's own rules; "
    "sending data to an outside service or deciding which projects may; "
    "anything about another project or another session; "
    "a command or physical action only the reader can do. "
    "Answer yes only if at least one ask is not owner-only, such as a design choice, "
    "which option or item to do first, whether to build, keep or close a feature, or whether to continue. "
    "Answer no if every ask is owner-only or nothing is asked."
)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def scrub(text, words) -> str:
    """Blank out e-mail addresses and the given words (case-insensitive, longest first)."""
    out = _EMAIL_RE.sub("[email]", text)
    kept = [w for w in words if w]
    if kept:
        pattern = "|".join(
            re.escape(w) for w in sorted(set(kept), key=len, reverse=True)
        )
        out = re.sub(pattern, "[x]", out, flags=re.IGNORECASE)
    return out


def read_words(path) -> list[str] | None:
    """Words to blank out, one per line; '#' lines and blank lines skipped; None when the file cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return [
                line.strip()
                for line in handle
                if line.strip() and not line.strip().startswith("#")
            ]
    except (OSError, UnicodeDecodeError):
        return None


def enabled(root) -> bool:
    """True when this project asks the model: PACKLEADER_NAG_MODEL=gemini, or nag.model = "gemini" in product.toml."""
    try:
        env = os.environ.get(MODEL_ENV, "").strip().lower()
        if env == "gemini":
            return True
        if env == "off":
            return False
        loaded = config.load(root)
        if loaded.errors:
            return False
        table = loaded.data.get("nag")
        return isinstance(table, dict) and table.get("model") == "gemini"
    except Exception:
        return False


def question_for(root, merge_ok=False, push_ok=False) -> str:
    """The question sent with each reply: QUESTION plus this project's policy."""
    text = QUESTION
    if merge_ok:
        text += " Exception: in this project a merge is not owner-only."
    if push_ok:
        text += " Exception: in this project a push is not owner-only."
    try:
        loaded = config.load(root)
        if not loaded.errors:
            extra = [
                s
                for s in policy.effective(loaded.data)["stop_for"]
                if s not in policy.STOP_FOR
            ]
            if extra:
                text += " Also owner-only: " + "; ".join(extra) + "."
    except Exception:
        pass
    return text


def ask(text, root, merge_ok=False, push_ok=False) -> float | None:
    """Probability that the reply asks the owner something the agent can decide, or None when the model cannot answer (no key, no scrub file, timeout, error)."""
    try:
        if not isinstance(text, str) or text.strip() == "":
            return None
        key = os.environ.get(KEY_ENV, "").strip()
        if key == "":
            return None
        loaded = config.load(root)
        if loaded.errors:
            return None
        data = loaded.data
        if isinstance(data, dict) and isinstance(data.get("nag"), dict):
            scrub_file = data.get("nag", {}).get("scrub_file")
        else:
            scrub_file = None
        if scrub_file is None:
            words: list = []
        elif isinstance(scrub_file, str) and scrub_file != "":
            if os.path.isabs(scrub_file):
                path = scrub_file
            else:
                path = os.path.join(root, scrub_file)
            words = read_words(path)
            if words is None:
                return None
        else:
            return None
        body = {
            "model": MODEL,
            "input": scrub(text, words)[-TAIL_CHARS:],
            "questions": {
                QUESTION_NAME: {
                    "type": "noul",
                    "instructions": question_for(root, merge_ok, push_ok),
                }
            },
        }
        request = urllib.request.Request(
            URL,
            data=json.dumps(body).encode("utf-8"),
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            answer = json.loads(response.read().decode("utf-8"))
        value = answer["answers"][QUESTION_NAME]["noul"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not 0 <= value <= 1:
            return None
        return float(value)
    except Exception:
        return None
