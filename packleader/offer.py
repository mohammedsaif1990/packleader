"""Offer a `pl` version and rules refresh in a trailing Stop-hook line (BL-88a).

Set `[update] auto_pl = true` in the user policy file to install a newer `pl` in the background instead of offering it.

Set `[update] auto_rules = true` in the user policy file to install the current rules block instead of offering it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from . import rules
from . import upgrade

CHECK_S = 86400
TELL_S = 86400
FETCH_TIMEOUT_S = 3

_RULES_BEGIN_RE = re.compile(r"^<!-- packleader:rules begin v(\d+) -->", re.MULTILINE)


def _installed() -> str:
    from . import __version__

    return __version__


def _auto() -> tuple[bool, bool]:
    try:
        raw = os.environ.get("PACKLEADER_USER_POLICY")
        if isinstance(raw, str) and raw != "":
            path = Path(raw)
        else:
            path = Path.home() / ".packleader" / "policy.toml"
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        if not isinstance(data, dict):
            return (False, False)
        table = data.get("update")
        if not isinstance(table, dict):
            return (False, False)
        return (table.get("auto_pl") is True, table.get("auto_rules") is True)
    except Exception:
        return (False, False)


def _spawn(argv) -> None:
    subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )


def _parse(text) -> tuple | None:
    if not isinstance(text, str):
        return None
    if re.fullmatch(r"\d+(\.\d+)*", text) is None:
        return None
    return tuple(int(part) for part in text.split("."))


def _state_path(home) -> Path:
    return (Path.home() if home is None else Path(home)) / ".packleader" / "offer.json"


def _load(path) -> dict:
    try:
        with open(path, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except Exception:
        return {}
    try:
        data = json.loads(text)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    cleaned: dict = {}
    checked = data.get("checked")
    if isinstance(checked, (int, float)) and not isinstance(checked, bool):
        cleaned["checked"] = checked
    latest = data.get("latest")
    if isinstance(latest, str):
        cleaned["latest"] = latest
    told = data.get("told")
    if isinstance(told, dict):
        good: dict = {}
        for key, value in told.items():
            if (
                isinstance(key, str)
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            ):
                good[key] = value
        cleaned["told"] = good
    return cleaned


def message(root, home=None, now=None) -> str:
    try:
        if os.environ.get("PACKLEADER_NO_UPDATE_CHECK") == "1":
            return ""
        if now is None:
            now = time.time()
        state = _load(_state_path(home))
        ran = False
        if "checked" not in state or now - state["checked"] >= CHECK_S:
            ran = True
            try:
                fresh = upgrade.latest("packleader", timeout=FETCH_TIMEOUT_S)
            except Exception:
                state["checked"] = now
            else:
                state["checked"] = now
                state["latest"] = fresh
        told = state.get("told")
        if not isinstance(told, dict):
            told = {}
        else:
            told = dict(told)
        state["told"] = told
        lines: list = []
        remembered = False
        latest = state.get("latest")
        installed = _installed()
        auto_pl, auto_rules = _auto()
        parsed_latest = _parse(latest)
        parsed_installed = _parse(installed)
        if (
            parsed_latest is not None
            and parsed_installed is not None
            and parsed_latest > parsed_installed
        ):
            key = "version:" + latest
            old = told.get(key)
            if key not in told or now - old >= TELL_S:
                if auto_pl:
                    try:
                        _spawn(
                            [
                                sys.executable,
                                "-m",
                                "packleader",
                                "upgrade",
                                "install",
                                "--version",
                                latest,
                                "--wait",
                                "30",
                            ]
                        )
                    except OSError:
                        lines.append(
                            'Packleader %s is out (you have %s). Say "upgrade" and I install it when nothing runs: pl upgrade install.'
                            % (latest, installed)
                        )
                    else:
                        lines.append(
                            "Packleader %s is installing in the background (you have %s); it waits until no pl job or review runs."
                            % (latest, installed)
                        )
                else:
                    lines.append(
                        'Packleader %s is out (you have %s). Say "upgrade" and I install it when nothing runs: pl upgrade install.'
                        % (latest, installed)
                    )
                told[key] = now
                remembered = True
        try:
            with open(
                Path(root) / "CLAUDE.md", "r", encoding="utf-8", newline=""
            ) as handle:
                claude_text = handle.read()
        except Exception:
            claude_text = None
        if claude_text is not None:
            match = _RULES_BEGIN_RE.search(claude_text)
            if match is not None and int(match.group(1)) < rules.RULES_VERSION:
                key = "rules:" + str(root)
                old = told.get(key)
                if key not in told or now - old >= TELL_S:
                    if auto_rules:
                        try:
                            result = rules.install(
                                Path(root) / "CLAUDE.md",
                                rules.render(*rules.notes_paths()),
                            )
                        except Exception:
                            lines.append(
                                'The Packleader rules in this CLAUDE.md are v%d, the current are v%d. Say "update rules" and I run: pl rules install.'
                                % (int(match.group(1)), rules.RULES_VERSION)
                            )
                        else:
                            if result == "updated":
                                lines.append(
                                    "The Packleader rules in this CLAUDE.md were v%d, now v%d (installed by auto_rules)."
                                    % (
                                        int(match.group(1)),
                                        rules.RULES_VERSION,
                                    )
                                )
                            else:
                                lines.append(
                                    'The Packleader rules in this CLAUDE.md are v%d, the current are v%d. Say "update rules" and I run: pl rules install.'
                                    % (
                                        int(match.group(1)),
                                        rules.RULES_VERSION,
                                    )
                                )
                    else:
                        lines.append(
                            'The Packleader rules in this CLAUDE.md are v%d, the current are v%d. Say "update rules" and I run: pl rules install.'
                            % (int(match.group(1)), rules.RULES_VERSION)
                        )
                    told[key] = now
                    remembered = True
        if ran or remembered:
            try:
                payload: dict = {}
                if "checked" in state:
                    payload["checked"] = state["checked"]
                if "latest" in state:
                    payload["latest"] = state["latest"]
                payload["told"] = told
                path = _state_path(home)
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(payload))
            except Exception:
                pass
        return "\n".join(lines)
    except Exception:
        return ""
