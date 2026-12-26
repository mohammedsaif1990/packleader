"""Ask Google's gemini-decision-2 whether a reply asks the owner something the agent can decide (BL-149)."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config, net, policy


URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
MODEL = "gemini-decision-2"
THRESHOLD = 0.5
TIMEOUT_S = 3
TAIL_CHARS = 2000
LOG_MAX_BYTES = 1_000_000
KEY_ENV = "GEMINI_API_KEY"
MODEL_ENV = "PACKLEADER_NAG_MODEL"
_USER_VARIABLES = "Environment"
QUESTION_NAME = "self_ask"
QUESTION = (
    "Read the whole reply, including closing 'Done / Ongoing / Left' lines and bullet lists. "
    "List every place where the writer asks or waits for the reader to choose, confirm, approve, "
    "or say whether to continue (for example 'your call', 'want me to', 'shall I', 'confirm', "
    "'let me know', 'needs your go', 'which option', 'decision on X'). "
    "A statement such as 'Decided: X' or 'I will do X unless you say otherwise' is not an ask. "
    "Clearing leftovers that tools rebuild (a stale lock file, a cache, build output, temporary files) "
    "is not owner-only. "
    "Owner-only asks are: a git push, merge, release, tag, deploy or publish; "
    "deleting or overwriting data; spending money or choosing a paid plan; "
    "installing, downloading or upgrading a tool, or installing an app on a device; "
    "a password, key, one-time code, login or access; "
    "changing, stopping or starting anything on a live server or production system, "
    "or a program the writer did not start; correcting business records or customer data; "
    "changing global settings, config files or the writer's own rules; "
    "sending data to an outside service or deciding which projects may; "
    "a fact or business decision only the reader has, such as who the customers are, what to sell, prices, "
    "store or bank account data, contact addresses or what a word means in the reader's business; "
    "anything about another project or another session; "
    "a command or physical action only the reader can do. "
    "Answer yes only if at least one ask is not owner-only, such as a design choice, "
    "which option or item to do first, whether to build, keep or close a feature, or whether to continue. "
    "Answer no if every ask is owner-only or nothing is asked."
)
WORK_NAME = "work_left"
WORK_THRESHOLD = 0.2
_WORK_START = (
    "Read the whole reply of a coding agent that is about to stop, including closing 'Done / Ongoing / Left' "
    "lines and bullet lists. Answer yes if there is work the writer could start right now by itself and has not "
    "started: a next step, item, fix or check that it lists as its own, recommends, or holds back until the reader "
    "says go, when the step itself needs no approval (reading, writing a brief, editing its own files, running tests "
    "or a review, preparing the next item). "
)
_WORK_HELD = (
    "A step held back with words such as 'on your go', 'say the word' or 'when you say so', and a fix or change the "
    "writer says it would make, still counts when the step itself needs no approval. "
)
_WORK_END = (
    "Answer no when every step left needs the reader first (push, merge, release, deploy, deleting data, "
    "installing, spending, a password or a fact only the reader has), can only start after a running job or test "
    "ends, or belongs to another project or session. Answer no if nothing is left."
)
# Three wordings of one question: their average misses fewer replies than any one of them.
WORK_QUESTIONS = {
    WORK_NAME + "_1": _WORK_START + _WORK_END,
    WORK_NAME + "_2": _WORK_START + _WORK_HELD + _WORK_END,
    WORK_NAME + "_3": (
        "A coding agent wrote this reply just before stopping. Is there anything it could go on with right now, "
        "without first getting something from the reader and without waiting for a running job? Count every step it "
        "recommends, offers, says it will do later, or lists as its own, also when it says it waits for a go on that "
        "step. Do not count push, merge, release, deploy, deleting data, installing, spending, secrets, facts only "
        "the reader has, or work of another project or session."
    ),
}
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


def api_key() -> str:
    """The model key: this process's KEY_ENV, else on Windows the user's variable of that name.

    A process started before the variable was set does not have it, and neither does any process it starts.
    """
    return os.environ.get(KEY_ENV, "").strip() or _user_variable(KEY_ENV)


def _user_variable(name) -> str:
    """A variable of the Windows user environment as the registry holds it now, else ""."""
    if os.name != "nt":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _USER_VARIABLES) as handle:
            value = winreg.QueryValueEx(handle, name)[0]
    except OSError:
        return ""
    return value.strip() if isinstance(value, str) else ""


def missing_key_note(root) -> str | None:
    """A line for a session that should ask the model but has no key, else None."""
    if not enabled(root) or api_key() != "":
        return None
    return (
        "Packleader: the yes/no model is switched on here, but this session has no %s, "
        "so the built-in question check is used; on Windows set it as a user variable, elsewhere start Claude Code from a terminal that has it."
        % KEY_ENV
    )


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


def log_decision(home, row) -> None:
    """Append one decision row to <home>/.packleader/nag/decisions.jsonl (BL-163)."""
    try:
        base = Path(home) if home is not None else Path.home()
        target = base / ".packleader" / "nag" / "decisions.jsonl"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            size = target.stat().st_size
        except OSError:
            size = None
        if size is not None and size > LOG_MAX_BYTES:
            try:
                os.replace(target, target.with_name("decisions.jsonl.1"))
            except OSError:
                pass
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
    except Exception:
        return None


def _cause(exc) -> str:
    """A short cause of a failed call for the log: "HTTP 429" or an exception type, never its message (BL-193)."""
    if isinstance(exc, urllib.error.HTTPError):
        return "HTTP %s" % exc.code
    inner = getattr(exc, "reason", None)
    if isinstance(exc, urllib.error.URLError) and isinstance(inner, BaseException):
        return type(inner).__name__
    return type(exc).__name__


def _number(answer, name) -> float | None:
    """The probability the answer holds under this question's name, or None."""
    try:
        value = answer["answers"][name]["noul"]
    except (KeyError, TypeError, IndexError):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        return None
    return float(value)


def ask(text, root, merge_ok=False, push_ok=False, detail=None) -> float | None:
    """Probability that the reply asks the owner something the agent can decide, or None when the model cannot answer (no key, no scrub file, timeout, error)."""
    def _fill(reason, ms, cause=None):
        if detail is not None:
            detail["reason"] = reason
            detail["ms"] = ms
            detail["cause"] = cause

    try:
        if not isinstance(text, str) or text.strip() == "":
            _fill("no_text", None)
            return None
        key = api_key()
        if key == "":
            _fill("no_key", None)
            return None
        loaded = config.load(root)
        if loaded.errors:
            _fill("config", None)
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
                _fill("scrub_file", None)
                return None
        else:
            _fill("scrub_file", None)
            return None
        body = {
            "model": MODEL,
            "input": scrub(text, words)[-TAIL_CHARS:],
            "questions": {
                QUESTION_NAME: {
                    "type": "noul",
                    "instructions": question_for(root, merge_ok, push_ok),
                },
                **{name: {"type": "noul", "instructions": q} for name, q in WORK_QUESTIONS.items()},
            },
        }
        request = urllib.request.Request(
            URL,
            data=json.dumps(body).encode("utf-8"),
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            method="POST",
        )
        start = time.monotonic()
        try:
            raw = net.read_url(request, TIMEOUT_S)
            ms = int((time.monotonic() - start) * 1000)
        except Exception as exc:
            ms = int((time.monotonic() - start) * 1000)
            if isinstance(exc, TimeoutError):
                _fill("timeout", ms)
                return None
            if isinstance(exc, urllib.error.URLError) and isinstance(
                getattr(exc, "reason", None), TimeoutError
            ):
                _fill("timeout", ms)
                return None
            _fill("error", ms, _cause(exc))
            return None
        try:
            answer = json.loads(raw.decode("utf-8"))
        except Exception:
            _fill("bad_answer", ms)
            return None
        try:
            value = answer["answers"][QUESTION_NAME]["noul"]
        except (KeyError, TypeError, IndexError):
            _fill("bad_answer", ms)
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _fill("bad_answer", ms)
            return None
        if not 0 <= value <= 1:
            _fill("bad_answer", ms)
            return None
        _fill("answer", ms)
        if detail is not None:
            numbers = [n for n in (_number(answer, name) for name in WORK_QUESTIONS) if n is not None]
            detail["work"] = sum(numbers) / len(numbers) if numbers else None
        return float(value)
    except Exception as exc:
        try:
            _fill("error", None, _cause(exc))
        except Exception:
            pass
        return None
