"""Load and validate ``.packleader/product.toml`` (schema 1)."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

PACK_DIR = ".packleader"
PACK_FILE = "product.toml"
SCHEMA = 1
JUDGE_MAX_ITEMS_DEFAULT = 5
JUDGE_EDIT_LINES_DEFAULT = 0
RED_TIMEOUT_S_DEFAULT = 1800

_PRODUCT_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

# {tests}, {test_classes} or, with a flag before each class, {test_classes:FLAG}
TEST_CMD_RE = re.compile(r"\{tests\}|\{test_classes(?::([^{}\s]+))?\}")

_OS_VALUES = ("windows", "linux", "macos")
_SHELL_VALUES = ("powershell", "posix")
_FORGE_VALUES = ("gitlab", "github", "none")
_REVIEWER_VALUES = ("radarhound", "none")

_ROLE_NAMES = ("judge", "inventory", "implementer")

_TOP_FIELDS = ("version", "schema", "product", "roles", "hosts", "members", "agents", "judge", "verify", "policy", "commit", "nag")
_ROLE_FIELDS = ("agent", "model", "effort", "fallback")
_HOST_FIELDS = ("ssh", "os", "work_root", "shell", "live_paths", "busy", "busy_wait")
_MEMBER_FIELDS = (
    "role", "base", "path", "remote", "forge", "host", "gates",
    "test_cmd", "busy_rc", "test_globs", "known_failures", "gate_retry",
    "gate_cwd", "gates_serial", "judge_path", "head_test",
)


@dataclass
class Loaded:
    path: Path
    data: dict
    errors: list[str]
    warnings: list[str]


def _type_name(value):
    """Short type name used in messages (``table`` for a dict)."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "str"
    if isinstance(value, int):
        return "int"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "table"
    return type(value).__name__


def _check_opt_str(table, key, dotted, errors):
    if key in table and not isinstance(table[key], str):
        errors.append(
            "%s.%s: expected str, got %s" % (dotted, key, _type_name(table[key]))
        )


def _check_one_of(value, dotted, allowed, errors):
    if not isinstance(value, str):
        errors.append("%s: expected str, got %s" % (dotted, _type_name(value)))
    elif value not in allowed:
        errors.append("%s: must be one of %s" % (dotted, ", ".join(allowed)))


def _check_str_list(value, dotted, errors):
    if not isinstance(value, list):
        errors.append("%s: expected list, got %s" % (dotted, _type_name(value)))
        return
    for index, item in enumerate(value):
        if not isinstance(item, str):
            errors.append(
                "%s[%d]: expected str, got %s" % (dotted, index, _type_name(item))
            )


def _check_role(table, dotted, errors, warnings):
    if not isinstance(table, dict):
        errors.append("%s: expected table, got %s" % (dotted, _type_name(table)))
        return
    for key in table:
        if key not in _ROLE_FIELDS:
            warnings.append("unknown key '%s.%s' ignored" % (dotted, key))
    if "agent" not in table:
        errors.append("%s.agent: required" % dotted)
    elif not isinstance(table["agent"], str):
        errors.append(
            "%s.agent: expected str, got %s" % (dotted, _type_name(table["agent"]))
        )
    elif not table["agent"].strip():
        errors.append("%s.agent: must not be empty" % dotted)
    _check_opt_str(table, "model", dotted, errors)
    _check_opt_str(table, "effort", dotted, errors)
    for key in ("model", "effort"):
        if key in table and isinstance(table[key], str) and not table[key].strip():
            errors.append("%s.%s: must not be empty" % (dotted, key))
    if "fallback" in table:
        _check_str_list(table["fallback"], dotted + ".fallback", errors)


_AGENT_KEYS = ("rw", "ro", "model", "effort", "env", "fallback_patterns", "timeout_s", "host")


_AGENT_PLACEHOLDERS = ("model", "effort", "workdir", "prompt", "task_file", "task_rel")
_AGENT_PLACEHOLDER_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _check_agent_argv(value, dotted, errors):
    if not isinstance(value, list):
        errors.append("%s: expected list, got %s" % (dotted, _type_name(value)))
        return
    if not value:
        errors.append("%s: must not be empty" % dotted)
        return
    for index, item in enumerate(value):
        if not isinstance(item, str):
            errors.append(
                "%s[%d]: expected str, got %s" % (dotted, index, _type_name(item))
            )
    for index, item in enumerate(value):
        if not isinstance(item, str):
            continue
        for match in _AGENT_PLACEHOLDER_RE.findall(item):
            name = match[1:-1]
            if name not in _AGENT_PLACEHOLDERS:
                errors.append(
                    "%s[%d]: unknown placeholder {%s}" % (dotted, index, name)
                )
    if not any(
        isinstance(item, str) and "{prompt}" in item for item in value
    ):
        errors.append("%s: must contain {prompt}" % dotted)


def load(root) -> Loaded:
    """Read ``<root>/.packleader/product.toml`` and validate it."""
    path = Path(root) / PACK_DIR / PACK_FILE
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError:
        try:
            in_git = (Path(root) / ".git").exists()
        except OSError:
            in_git = False
        if in_git:
            return Loaded(
                path=path,
                data={},
                errors=[
                    "%s: not found (%s is a git checkout: --root must be the project root that holds .packleader, not a member worktree; or run pl init to create it)"
                    % (path, root)
                ],
                warnings=[],
            )
        return Loaded(
            path=path,
            data={},
            errors=["%s: not found (run pl init to create it)" % path],
            warnings=[],
        )
    except (OSError, UnicodeDecodeError) as exc:
        return Loaded(
            path=path,
            data={},
            errors=["%s: cannot read: %s" % (path, exc)],
            warnings=[],
        )
    except tomllib.TOMLDecodeError as exc:
        return Loaded(
            path=path,
            data={},
            errors=["%s: invalid TOML: %s" % (path, exc)],
            warnings=[],
        )
    errors, warnings = validate(data)
    return Loaded(path=path, data=data, errors=errors, warnings=warnings)


def validate(data) -> tuple[list[str], list[str]]:
    """Check ``data`` against schema 1; return ``(errors, warnings)``.

    Pure: never raises on a dict. Both lists are sorted by message text.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(data, dict):
        return (["expected table, got %s" % _type_name(data)], [])
    for key in data:
        if key not in _TOP_FIELDS:
            warnings.append("unknown key '%s' ignored" % key)
    if "version" not in data:
        errors.append("version: required")
    elif not isinstance(data["version"], str):
        errors.append(
            "version: expected str, got %s" % _type_name(data["version"])
        )
    elif not data["version"].strip():
        errors.append("version: must not be empty")
    if "schema" not in data:
        errors.append("schema: required")
    elif isinstance(data["schema"], bool) or not isinstance(data["schema"], int):
        errors.append(
            "schema: expected int, got %s" % _type_name(data["schema"])
        )
    elif data["schema"] != SCHEMA:
        errors.append(
            "schema: unsupported schema %s (this Packleader reads schema 1)"
            % data["schema"]
        )
    if "product" not in data:
        errors.append("product: required")
    elif not isinstance(data["product"], str):
        errors.append(
            "product: expected str, got %s" % _type_name(data["product"])
        )
    elif not _PRODUCT_RE.match(data["product"]):
        errors.append("product: must match ^[a-z0-9][a-z0-9-]*$")
    if "roles" in data:
        roles = data["roles"]
        if not isinstance(roles, dict):
            errors.append("roles: expected table, got %s" % _type_name(roles))
        else:
            for key in roles:
                if key not in _ROLE_NAMES and key != "reviewer":
                    warnings.append("unknown key 'roles.%s' ignored" % key)
            for name in _ROLE_NAMES:
                if name in roles:
                    _check_role(roles[name], "roles." + name, errors, warnings)
            if "reviewer" in roles:
                _check_one_of(
                    roles["reviewer"], "roles.reviewer", _REVIEWER_VALUES, errors
                )
    host_names: set[str] = set()
    host_os: dict[str, str] = {}
    if "hosts" in data:
        hosts = data["hosts"]
        if not isinstance(hosts, dict):
            errors.append("hosts: expected table, got %s" % _type_name(hosts))
        else:
            for name, table in hosts.items():
                host_names.add(name)
                if isinstance(table, dict) and isinstance(table.get("os"), str):
                    host_os[name] = table["os"]
                dotted = "hosts.%s" % name
                if not _NAME_RE.match(name):
                    errors.append(
                        "%s: must match ^[a-z0-9][a-z0-9_-]*$" % dotted
                    )
                if not isinstance(table, dict):
                    errors.append(
                        "%s: expected table, got %s" % (dotted, _type_name(table))
                    )
                    continue
                for key in table:
                    if key not in _HOST_FIELDS:
                        warnings.append("unknown key '%s.%s' ignored" % (dotted, key))
                is_local = name == "local"
                if is_local and "ssh" in table:
                    errors.append(
                        "%s.ssh: not allowed (the local host never uses ssh)"
                        % dotted
                    )
                for key in ("ssh", "work_root"):
                    if key in table:
                        if is_local and key == "ssh":
                            continue
                        if not isinstance(table[key], str):
                            errors.append(
                                "%s.%s: expected str, got %s"
                                % (dotted, key, _type_name(table[key]))
                            )
                        elif not table[key].strip():
                            errors.append(
                                "%s.%s: must not be empty" % (dotted, key)
                            )
                    elif not is_local:
                        errors.append("%s.%s: required" % (dotted, key))
                if "os" in table:
                    _check_one_of(table["os"], dotted + ".os", _OS_VALUES, errors)
                elif not is_local:
                    errors.append("%s.os: required" % dotted)
                if "shell" in table:
                    _check_one_of(
                        table["shell"], dotted + ".shell", _SHELL_VALUES, errors
                    )
                if "live_paths" in table:
                    _check_str_list(
                        table["live_paths"], dotted + ".live_paths", errors
                    )
                if "busy" in table:
                    if is_local:
                        errors.append(
                            "%s.busy: not supported (checked on remote hosts only)"
                            % dotted
                        )
                    else:
                        _check_str_list(
                            table["busy"], dotted + ".busy", errors
                        )
                        if isinstance(table["busy"], list):
                            for index, item in enumerate(table["busy"]):
                                if isinstance(item, str) and not item.strip():
                                    errors.append(
                                        "%s.busy[%d]: must not be empty"
                                        % (dotted, index)
                                    )
                if "busy_wait" in table:
                    if is_local:
                        errors.append(
                            "%s.busy_wait: not supported (checked on remote hosts only)"
                            % dotted
                        )
                    else:
                        value = table["busy_wait"]
                        if isinstance(value, bool) or not isinstance(value, int):
                            errors.append(
                                "%s.busy_wait: expected int, got %s"
                                % (dotted, _type_name(value))
                            )
                        elif value < 0:
                            errors.append(
                                "%s.busy_wait: must be >= 0" % dotted
                            )
    if "members" not in data:
        errors.append("members: at least one member is required")
    elif not isinstance(data["members"], dict):
        errors.append(
            "members: expected table, got %s" % _type_name(data["members"])
        )
    elif not data["members"]:
        errors.append("members: at least one member is required")
    else:
        for member_id, table in data["members"].items():
            dotted = "members.%s" % member_id
            if not _NAME_RE.match(member_id):
                errors.append(
                    "%s: must match ^[a-z0-9][a-z0-9_-]*$" % dotted
                )
            if not isinstance(table, dict):
                errors.append(
                    "%s: expected table, got %s" % (dotted, _type_name(table))
                )
                continue
            for key in table:
                if key not in _MEMBER_FIELDS:
                    warnings.append("unknown key '%s.%s' ignored" % (dotted, key))
            for key in ("role", "base"):
                if key not in table:
                    errors.append("%s.%s: required" % (dotted, key))
                elif not isinstance(table[key], str):
                    errors.append(
                        "%s.%s: expected str, got %s"
                        % (dotted, key, _type_name(table[key]))
                    )
                elif not table[key].strip():
                    errors.append(
                        "%s.%s: must not be empty" % (dotted, key)
                    )
            _check_opt_str(table, "path", dotted, errors)
            _check_opt_str(table, "remote", dotted, errors)
            _check_opt_str(table, "judge_path", dotted, errors)
            for key in ("path", "remote", "judge_path"):
                if key in table and isinstance(table[key], str) and not table[key].strip():
                    errors.append("%s.%s: must not be empty" % (dotted, key))
            if "forge" in table:
                _check_one_of(
                    table["forge"], dotted + ".forge", _FORGE_VALUES, errors
                )
            if "host" in table:
                if not isinstance(table["host"], str):
                    errors.append(
                        "%s.host: expected str, got %s"
                        % (dotted, _type_name(table["host"]))
                    )
                elif table["host"] != "local" and table["host"] not in host_names:
                    errors.append(
                        "%s.host: unknown host '%s'" % (dotted, table["host"])
                    )
            if "gates" in table:
                gates = table["gates"]
                if not isinstance(gates, dict):
                    errors.append(
                        "%s.gates: expected table, got %s"
                        % (dotted, _type_name(gates))
                    )
                else:
                    for gate_name, gate_cmd in gates.items():
                        if (
                            not isinstance(gate_name, str)
                            or not _NAME_RE.match(gate_name)
                            or len(gate_name) > 35
                        ):
                            errors.append(
                                "%s.gates.%s: bad gate name"
                                % (dotted, gate_name)
                            )
                        if not isinstance(gate_cmd, str) or not gate_cmd:
                            errors.append(
                                "%s.gates.%s: expected non-empty str"
                                % (dotted, gate_name)
                            )
                        elif (
                            '"' in gate_cmd
                            and isinstance(table.get("host"), str)
                            and host_os.get(table["host"]) == "windows"
                        ):
                            warnings.append(
                                "%s.gates.%s: a double quote cannot run on windows host '%s'; the host refuses it (use single quotes or a script file)"
                                % (dotted, gate_name, table["host"])
                            )
            if "gate_cwd" in table:
                gate_cwd = table["gate_cwd"]
                if not isinstance(gate_cwd, dict):
                    errors.append(
                        "%s.gate_cwd: expected table, got %s"
                        % (dotted, _type_name(gate_cwd))
                    )
                else:
                    gates_table = table.get("gates")
                    if not isinstance(gates_table, dict):
                        gates_table = {}
                    for gate_name, choice in gate_cwd.items():
                        if choice not in ("worktree", "root"):
                            errors.append(
                                "%s.gate_cwd.%s: expected 'worktree' or 'root'"
                                % (dotted, gate_name)
                            )
                        if gate_name not in gates_table:
                            errors.append(
                                "%s.gate_cwd.%s: no such gate in %s.gates"
                                % (dotted, gate_name, dotted)
                            )
            if "test_cmd" in table:
                test_cmd = table["test_cmd"]
                if not isinstance(test_cmd, str):
                    errors.append(
                        "%s.test_cmd: expected str, got %s"
                        % (dotted, _type_name(test_cmd))
                    )
                elif not TEST_CMD_RE.search(test_cmd):
                    errors.append(
                        "%s.test_cmd: must contain {tests} or {test_classes}" % dotted
                    )
            if "busy_rc" in table:
                busy_rc = table["busy_rc"]
                if (
                    isinstance(busy_rc, bool)
                    or not isinstance(busy_rc, int)
                    or busy_rc < 1
                    or busy_rc > 255
                ):
                    errors.append(
                        "%s.busy_rc: expected int 1-255, got %r"
                        % (dotted, busy_rc)
                    )
            if "test_globs" in table:
                test_globs = table["test_globs"]
                if not isinstance(test_globs, list) or any(
                    not isinstance(item, str) or not item
                    for item in test_globs
                ):
                    errors.append(
                        "%s.test_globs: expected list of strings" % dotted
                    )
            if "known_failures" in table:
                known = table["known_failures"]
                if not isinstance(known, list) or any(
                    not isinstance(item, str) or not item
                    for item in known
                ):
                    errors.append(
                        "%s.known_failures: expected list of strings"
                        % dotted
                    )
            if "gate_retry" in table:
                retry = table["gate_retry"]
                if (
                    isinstance(retry, bool)
                    or not isinstance(retry, int)
                    or retry < 0
                    or retry > 3
                ):
                    errors.append(
                        "%s.gate_retry: expected int 0-3" % dotted
                    )
            if "head_test" in table and not isinstance(table["head_test"], bool):
                errors.append("%s.head_test: expected bool, got %s" % (dotted, _type_name(table["head_test"])))
            if "gates_serial" in table and not isinstance(
                table["gates_serial"], bool
            ):
                errors.append(
                    "%s.gates_serial: expected bool, got %s"
                    % (dotted, _type_name(table["gates_serial"]))
                )
    from .agents.shipped import SHIPPED

    agents_data: dict = {}
    if "agents" in data:
        agents = data["agents"]
        if not isinstance(agents, dict):
            errors.append("agents: expected table, got %s" % _type_name(agents))
        else:
            agents_data = agents
            for name, table in agents.items():
                dotted = "agents.%s" % name
                if not _NAME_RE.match(name):
                    errors.append(
                        "%s: must match ^[a-z0-9][a-z0-9_-]*$" % dotted
                    )
                if not isinstance(table, dict):
                    errors.append(
                        "%s: expected table, got %s" % (dotted, _type_name(table))
                    )
                    continue
                for key in table:
                    if key not in _AGENT_KEYS:
                        warnings.append(
                            "unknown key '%s.%s' ignored" % (dotted, key)
                        )
                if "rw" in table:
                    _check_agent_argv(table["rw"], dotted + ".rw", errors)
                elif name not in SHIPPED:
                    errors.append("%s.rw: required" % dotted)
                if "ro" in table:
                    _check_agent_argv(table["ro"], dotted + ".ro", errors)
                _check_opt_str(table, "model", dotted, errors)
                _check_opt_str(table, "effort", dotted, errors)
                if (
                    "model" in table
                    and isinstance(table["model"], str)
                    and not table["model"].strip()
                ):
                    errors.append("%s.model: must not be empty" % dotted)
                if (
                    "effort" in table
                    and isinstance(table["effort"], str)
                    and not table["effort"].strip()
                ):
                    errors.append("%s.effort: must not be empty" % dotted)
                if "env" in table:
                    env = table["env"]
                    if not isinstance(env, dict):
                        errors.append(
                            "%s.env: expected table, got %s"
                            % (dotted, _type_name(env))
                        )
                    else:
                        for env_key, env_value in env.items():
                            if not _ENV_KEY_RE.match(str(env_key)):
                                errors.append(
                                    "%s.env.%s: invalid variable name"
                                    % (dotted, env_key)
                                )
                            if not isinstance(env_value, str):
                                errors.append(
                                    "%s.env.%s: expected str, got %s"
                                    % (dotted, env_key, _type_name(env_value))
                                )
                if "fallback_patterns" in table:
                    _check_str_list(
                        table["fallback_patterns"],
                        dotted + ".fallback_patterns",
                        errors,
                    )
                if "timeout_s" in table:
                    timeout = table["timeout_s"]
                    if isinstance(timeout, bool) or not isinstance(timeout, int):
                        errors.append(
                            "%s.timeout_s: expected int, got %s"
                            % (dotted, _type_name(timeout))
                        )
                    elif timeout <= 0:
                        errors.append("%s.timeout_s: must be > 0" % dotted)
                if "host" in table:
                    if not isinstance(table["host"], str):
                        errors.append(
                            "%s.host: expected str, got %s"
                            % (dotted, _type_name(table["host"]))
                        )
                    elif table["host"] != "local" and table["host"] not in host_names:
                        errors.append(
                            "%s.host: unknown host '%s'" % (dotted, table["host"])
                        )
    if isinstance(data.get("roles"), dict):
        known = set(SHIPPED) | set(agents_data)
        for role_name in _ROLE_NAMES:
            table = data["roles"].get(role_name)
            if not isinstance(table, dict):
                continue
            agent = table.get("agent")
            if isinstance(agent, str) and agent.strip() and agent not in known:
                errors.append(
                    "roles.%s.agent: unknown agent '%s'" % (role_name, agent)
                )
            fallback = table.get("fallback")
            if isinstance(fallback, list):
                for index, item in enumerate(fallback):
                    if isinstance(item, str):
                        part = item.split(":", 1)[0]
                        if part not in known:
                            errors.append(
                                "roles.%s.fallback[%d]: unknown agent '%s'"
                                % (role_name, index, part)
                            )
    if "judge" in data:
        _judge_table = data["judge"]
        if not isinstance(_judge_table, dict):
            errors.append(
                "judge: expected table, got %s" % _type_name(_judge_table)
            )
        else:
            for _judge_key in _judge_table:
                if _judge_key not in ("rules", "gate_modules", "max_items", "edit_lines"):
                    warnings.append(
                        "unknown key 'judge.%s' ignored" % _judge_key
                    )
            if "rules" in _judge_table:
                _judge_rules = _judge_table["rules"]
                if not isinstance(_judge_rules, list) or any(
                    not isinstance(_judge_item, str)
                    for _judge_item in _judge_rules
                ):
                    errors.append("judge.rules: expected list of strings")
                else:
                    for _judge_item in _judge_rules:
                        if not _judge_item:
                            errors.append("judge.rules: empty path")
            if "gate_modules" in _judge_table:
                _judge_modules = _judge_table["gate_modules"]
                if not isinstance(_judge_modules, list) or any(
                    not isinstance(_judge_item, str)
                    for _judge_item in _judge_modules
                ):
                    errors.append(
                        "judge.gate_modules: expected list of strings"
                    )
                else:
                    for _judge_item in _judge_modules:
                        if not _judge_item:
                            errors.append("judge.gate_modules: empty path")
            if "max_items" in _judge_table:
                _judge_max = _judge_table["max_items"]
                if (
                    isinstance(_judge_max, bool)
                    or not isinstance(_judge_max, int)
                    or _judge_max < 1
                ):
                    errors.append(
                        "judge.max_items: expected integer 1 or more"
                    )
            if "edit_lines" in _judge_table:
                _judge_edit = _judge_table["edit_lines"]
                if (
                    isinstance(_judge_edit, bool)
                    or not isinstance(_judge_edit, int)
                    or _judge_edit < 0
                ):
                    errors.append(
                        "judge.edit_lines: expected integer 0 or more"
                    )
    if "verify" in data:
        _verify_table = data["verify"]
        if not isinstance(_verify_table, dict):
            errors.append(
                "verify: expected table, got %s" % _type_name(_verify_table)
            )
        else:
            for _verify_key in _verify_table:
                if _verify_key not in ("eol", "flag_keywords", "scope", "red_timeout_s"):
                    warnings.append(
                        "unknown key 'verify.%s' ignored" % _verify_key
                    )
            if "eol" in _verify_table:
                _check_one_of(
                    _verify_table["eol"], "verify.eol", ("lf", "off"), errors
                )
            if "scope" in _verify_table:
                _check_one_of(
                    _verify_table["scope"], "verify.scope",
                    ("flag", "off"), errors,
                )
            if "red_timeout_s" in _verify_table:
                _red_timeout = _verify_table["red_timeout_s"]
                if isinstance(_red_timeout, bool) or not isinstance(_red_timeout, int) or _red_timeout < 1:
                    errors.append("verify.red_timeout_s: expected integer 1 or more")
            if "flag_keywords" in _verify_table:
                _flag_keywords = _verify_table["flag_keywords"]
                if not isinstance(_flag_keywords, list) or any(
                    not isinstance(_flag_item, str) or not _flag_item
                    for _flag_item in _flag_keywords
                ):
                    errors.append(
                        "verify.flag_keywords: expected list of strings"
                    )
    if "policy" in data:
        _policy_table = data["policy"]
        if not isinstance(_policy_table, dict):
            errors.append(
                "policy: expected table, got %s" % _type_name(_policy_table)
            )
        else:
            for _policy_key in _policy_table:
                if _policy_key not in (
                    "auto_merge_when_clean",
                    "auto_push_when_clean",
                    "min_judge_score",
                    "max_review_fix_rounds",
                    "merged_card_state",
                    "extra_stop_for",
                ):
                    warnings.append(
                        "unknown key 'policy.%s' ignored" % _policy_key
                    )
            if "auto_merge_when_clean" in _policy_table:
                if not isinstance(
                    _policy_table["auto_merge_when_clean"], bool
                ):
                    errors.append(
                        "policy.auto_merge_when_clean: expected true or false"
                    )
            if "auto_push_when_clean" in _policy_table:
                if not isinstance(
                    _policy_table["auto_push_when_clean"], bool
                ):
                    errors.append(
                        "policy.auto_push_when_clean: expected true or false"
                    )
            if "min_judge_score" in _policy_table:
                _policy_score = _policy_table["min_judge_score"]
                if (
                    isinstance(_policy_score, bool)
                    or not isinstance(_policy_score, int)
                    or not 1 <= _policy_score <= 10
                ):
                    errors.append(
                        "policy.min_judge_score: expected integer 1 to 10"
                    )
            if "max_review_fix_rounds" in _policy_table:
                _policy_rounds = _policy_table["max_review_fix_rounds"]
                if (
                    isinstance(_policy_rounds, bool)
                    or not isinstance(_policy_rounds, int)
                    or not 0 <= _policy_rounds <= 10
                ):
                    errors.append(
                        "policy.max_review_fix_rounds: expected integer 0 to 10"
                    )
            if "merged_card_state" in _policy_table:
                _policy_state = _policy_table["merged_card_state"]
                if not isinstance(_policy_state, str) or not _policy_state.strip():
                    errors.append(
                        "policy.merged_card_state: expected non-empty string"
                    )
            if "extra_stop_for" in _policy_table:
                _policy_extra = _policy_table["extra_stop_for"]
                if not isinstance(_policy_extra, list) or any(
                    not isinstance(_policy_item, str) or not _policy_item.strip()
                    for _policy_item in _policy_extra
                ):
                    errors.append(
                        "policy.extra_stop_for: expected list of strings"
                    )
    if "commit" in data:
        _commit_table = data["commit"]
        if not isinstance(_commit_table, dict):
            errors.append(
                "commit: expected table, got %s" % _type_name(_commit_table)
            )
        else:
            for _commit_key in _commit_table:
                if _commit_key not in ("trailer",):
                    warnings.append(
                        "unknown key 'commit.%s' ignored" % _commit_key
                    )
            if "trailer" in _commit_table:
                _commit_trailer = _commit_table["trailer"]
                if (
                    not isinstance(_commit_trailer, str)
                    or not _commit_trailer.strip()
                ):
                    errors.append(
                        "commit.trailer: expected non-empty string"
                    )
    if "nag" in data:
        _nag_table = data["nag"]
        if not isinstance(_nag_table, dict):
            errors.append(
                "nag: expected table, got %s" % _type_name(_nag_table)
            )
        else:
            for _nag_key in _nag_table:
                if _nag_key not in ("model", "scrub_file"):
                    warnings.append(
                        "unknown key 'nag.%s' ignored" % _nag_key
                    )
            if "model" in _nag_table:
                _check_one_of(
                    _nag_table["model"], "nag.model", ("off", "gemini"), errors
                )
            if "scrub_file" in _nag_table:
                _nag_scrub = _nag_table["scrub_file"]
                if not isinstance(_nag_scrub, str) or _nag_scrub == "":
                    errors.append(
                        "nag.scrub_file: expected non-empty string"
                    )
    errors.sort()
    warnings.sort()
    return (errors, warnings)


def notes(data) -> list[str]:
    """Name the keys a round needs that ``data`` does not set."""
    if not isinstance(data, dict):
        return []
    items: list[str] = []
    roles = data.get("roles")
    table = roles.get("implementer") if isinstance(roles, dict) else None
    agent = table.get("agent") if isinstance(table, dict) else None
    if not isinstance(agent, str) or not agent.strip():
        items.append(
            'roles.implementer is not set: pl implement needs it (add [roles.implementer] with agent = "claude")'
        )
    members = data.get("members")
    if isinstance(members, dict):
        for member_id, mtable in members.items():
            if not isinstance(mtable, dict):
                continue
            test_cmd = mtable.get("test_cmd")
            if not isinstance(test_cmd, str) or not test_cmd:
                items.append(
                    'members.%s.test_cmd is not set: pl verify needs it to run the new tests on the base commit (example: test_cmd = "python -m unittest {tests}")'
                    % member_id
                )
            host = mtable.get("host")
            judge_path = mtable.get("judge_path")
            if (
                isinstance(host, str)
                and host != "local"
                and (not isinstance(judge_path, str) or not judge_path)
            ):
                items.append(
                    "members.%s.judge_path is not set: member %s is on host %s, so pl judge run cannot read its repository on this machine (set judge_path to a clone of it here; path stays the repository on the host)"
                    % (member_id, member_id, mtable["host"])
                )
    return items


def judge_max_items(data) -> int:
    """Return the configured judge Do-section item limit (default 5)."""
    judge = data.get("judge") if isinstance(data, dict) else None
    if isinstance(judge, dict):
        value = judge.get("max_items")
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and value >= 1
        ):
            return value
    return JUDGE_MAX_ITEMS_DEFAULT


def judge_edit_lines(data) -> int:
    """Return how many lines of a judged brief may change before `pl put` asks for a new try (default 0)."""
    judge = data.get("judge") if isinstance(data, dict) else None
    if isinstance(judge, dict):
        value = judge.get("edit_lines")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return JUDGE_EDIT_LINES_DEFAULT


def commit_trailer(data) -> str | None:
    """Return the [commit] trailer text to add to every commit message, or None."""
    commit = data.get("commit") if isinstance(data, dict) else None
    if isinstance(commit, dict):
        trailer = commit.get("trailer")
        if isinstance(trailer, str) and trailer.strip():
            return trailer.strip()
    return None
