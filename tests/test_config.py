"""Config load and validate (Do 3)."""

import contextlib
import io
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packleader import config


def _write_pack(root, text):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    path = pack_dir / "product.toml"
    path.write_text(text, encoding="utf-8")
    return path


MINIMAL_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.api]
role = "api"
base = "main"
"""


def _minimal_data():
    return tomllib.loads(MINIMAL_TOML)


class MinimalPackTest(unittest.TestCase):
    def test_t5_minimal_pack_is_valid(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-config-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            loaded = config.load(tmp)
        self.assertEqual(loaded.errors, [])
        self.assertEqual(loaded.warnings, [])


class LoadErrorsTest(unittest.TestCase):
    def test_t6_load_missing_or_invalid_file(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-config-") as tmp:
            loaded = config.load(tmp)
        self.assertEqual(len(loaded.errors), 1)
        self.assertTrue(loaded.errors[0].endswith(": not found (run pl init to create it)"))
        with tempfile.TemporaryDirectory(prefix="pl-test-config-") as tmp:
            _write_pack(tmp, "x = = 1\n")
            loaded = config.load(tmp)
        self.assertEqual(len(loaded.errors), 1)
        self.assertIn("invalid TOML:", loaded.errors[0])


class ConfigErrorsTest(unittest.TestCase):
    def test_t7_config_error_messages(self):
        data = _minimal_data()
        data["schema"] = True
        errors, _warnings = config.validate(data)
        self.assertIn("schema: expected int, got bool", errors)
        data = _minimal_data()
        data["schema"] = 2
        errors, _warnings = config.validate(data)
        self.assertIn(
            "schema: unsupported schema 2 (this Packleader reads schema 1)", errors
        )
        data = _minimal_data()
        data["members"]["api"]["host"] = "build"
        errors, _warnings = config.validate(data)
        self.assertIn("members.api.host: unknown host 'build'", errors)
        data = _minimal_data()
        data["hosts"] = {"build": {"ssh": "build-box"}}
        errors, _warnings = config.validate(data)
        self.assertIn("hosts.build.os: required", errors)
        self.assertIn("hosts.build.work_root: required", errors)
        data = _minimal_data()
        data["members"]["api"]["forge"] = "svn"
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.forge: must be one of gitlab, github, none", errors
        )
        data = _minimal_data()
        del data["members"]
        errors, _warnings = config.validate(data)
        self.assertIn("members: at least one member is required", errors)


class UnknownKeyTest(unittest.TestCase):
    def test_t8_unknown_member_key_warns(self):
        data = _minimal_data()
        data["members"]["api"]["colour"] = "red"
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertIn("unknown key 'members.api.colour' ignored", warnings)


class TableErrorsTest(unittest.TestCase):
    def test_t13_non_table_members(self):
        data = _minimal_data()
        data["members"] = 3
        errors, _warnings = config.validate(data)
        self.assertEqual(errors, ["members: expected table, got int"])
        data = _minimal_data()
        data["members"]["api"] = "x"
        errors, warnings = config.validate(data)
        self.assertIn("members.api: expected table, got str", errors)
        for warning in warnings:
            self.assertNotIn("members.api.", warning)


class ListErrorsTest(unittest.TestCase):
    def test_t15_list_element_and_type_errors(self):
        data = _minimal_data()
        data["roles"] = {"judge": {"agent": "claude", "fallback": ["muse", 3]}}
        errors, _warnings = config.validate(data)
        self.assertIn(
            "roles.judge.fallback[1]: expected str, got int", errors
        )
        data = _minimal_data()
        data["hosts"] = {
            "build": {
                "ssh": "build-box",
                "os": "linux",
                "work_root": "/srv/acme",
                "live_paths": "/srv/live",
            }
        }
        errors, _warnings = config.validate(data)
        self.assertIn("hosts.build.live_paths: expected list, got str", errors)


class NamesAndTopLevelTest(unittest.TestCase):
    def test_t17_product_name_and_top_level_key(self):
        data = _minimal_data()
        data["product"] = "Acme!"
        errors, _warnings = config.validate(data)
        self.assertIn("product: must match ^[a-z0-9][a-z0-9-]*$", errors)
        data = _minimal_data()
        data["colour"] = 1
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertIn("unknown key 'colour' ignored", warnings)


class LoadUnreadableTest(unittest.TestCase):
    def test_b1b_t14_load_unreadable_path(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-config-") as tmp:
            pack_dir = Path(tmp) / ".packleader"
            pack_dir.mkdir(parents=True, exist_ok=True)
            (pack_dir / "product.toml").mkdir()
            loaded = config.load(tmp)
        self.assertEqual(len(loaded.errors), 1)
        self.assertIn(": cannot read: ", loaded.errors[0])
        with tempfile.TemporaryDirectory(prefix="pl-test-config-") as tmp:
            pack_dir = Path(tmp) / ".packleader"
            pack_dir.mkdir(parents=True, exist_ok=True)
            (pack_dir / "product.toml").write_bytes(b"\xff\xfe = 1")
            loaded = config.load(tmp)
        self.assertEqual(len(loaded.errors), 1)
        self.assertIn(": cannot read: ", loaded.errors[0])


class EmptyStringTest(unittest.TestCase):
    def test_b1b_t15_empty_strings_rejected(self):
        data = _minimal_data()
        data["members"]["api"]["base"] = ""
        errors, _warnings = config.validate(data)
        self.assertIn("members.api.base: must not be empty", errors)
        data = _minimal_data()
        data["members"]["api"]["role"] = "  "
        errors, _warnings = config.validate(data)
        self.assertIn("members.api.role: must not be empty", errors)
        data = _minimal_data()
        data["roles"] = {"judge": {"agent": ""}}
        errors, _warnings = config.validate(data)
        self.assertIn("roles.judge.agent: must not be empty", errors)


class Bl14EmptyPathRemoteTest(unittest.TestCase):
    def test_bl14_t1_empty_path_remote(self):
        for key in ("path", "remote"):
            for value in ("", "  "):
                data = _minimal_data()
                data["members"]["api"][key] = value
                errors, _warnings = config.validate(data)
                self.assertIn(
                    "members.api.%s: must not be empty" % key, errors
                )

    def test_bl14_t2_non_str_one_error(self):
        data = _minimal_data()
        data["members"]["api"]["path"] = 5
        errors, _warnings = config.validate(data)
        self.assertIn("members.api.path: expected str, got int", errors)
        self.assertFalse(
            [e for e in errors if e.startswith("members.api.path: must not be empty")]
        )
        self.assertEqual(
            len([e for e in errors if e.startswith("members.api.path:")]), 1
        )


class LocalSshTest(unittest.TestCase):
    def test_b1b_t16_local_ssh_not_allowed(self):
        data = _minimal_data()
        data["hosts"] = {"local": {"ssh": "x"}}
        errors, _warnings = config.validate(data)
        self.assertIn(
            "hosts.local.ssh: not allowed (the local host never uses ssh)",
            errors,
        )


class VersionEmptyTest(unittest.TestCase):
    def test_b1b_t27_version_must_not_be_empty(self):
        data = _minimal_data()
        data["version"] = "  "
        errors, _warnings = config.validate(data)
        self.assertIn("version: must not be empty", errors)


class B3aT11CustomTemplateChecksTest(unittest.TestCase):
    def test_b3a_t11_agent_argv_model_env_checks(self):
        data = _minimal_data()
        data["agents"] = {"mine": {"rw": ["mine", "{promt}"]}}
        errors, _warnings = config.validate(data)
        self.assertIn(
            "agents.mine.rw[1]: unknown placeholder {promt}", errors
        )
        data = _minimal_data()
        data["agents"] = {"mine": {"rw": ["mine", "--go"]}}
        errors, _warnings = config.validate(data)
        self.assertIn("agents.mine.rw: must contain {prompt}", errors)
        data = _minimal_data()
        data["agents"] = {"muse": {"model": ""}}
        errors, _warnings = config.validate(data)
        self.assertIn("agents.muse.model: must not be empty", errors)
        data = _minimal_data()
        data["agents"] = {
            "mine": {"rw": ["mine", "{prompt}"], "env": {"A=B": "x"}}
        }
        errors, _warnings = config.validate(data)
        self.assertIn(
            "agents.mine.env.A=B: invalid variable name", errors
        )


class B3aAgentsTest(unittest.TestCase):
    def test_b3a_t5_custom_agents_and_role_checks(self):
        data = _minimal_data()
        data["roles"] = {"judge": {"agent": "nope"}}
        errors, _warnings = config.validate(data)
        self.assertIn("roles.judge.agent: unknown agent 'nope'", errors)
        data = _minimal_data()
        data["roles"] = {
            "judge": {
                "agent": "claude",
                "fallback": ["claude:claude-sonnet-5-5", "ghost"],
            }
        }
        errors, _warnings = config.validate(data)
        self.assertIn("roles.judge.fallback[1]: unknown agent 'ghost'", errors)
        data = _minimal_data()
        data["roles"] = {"judge": {"agent": ""}}
        errors, _warnings = config.validate(data)
        self.assertIn("roles.judge.agent: must not be empty", errors)
        self.assertFalse([e for e in errors if "unknown agent" in e])
        data = _minimal_data()
        data["agents"] = {"mine": {"rw": ["mine", "{prompt}"]}}
        data["roles"] = {"judge": {"agent": "mine"}}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        data = _minimal_data()
        data["agents"] = {"mine": {}}
        errors, _warnings = config.validate(data)
        self.assertIn("agents.mine.rw: required", errors)
        data = _minimal_data()
        data["agents"] = {"mine": {"rw": ["mine", "{prompt}"], "timeout_s": 0}}
        errors, _warnings = config.validate(data)
        self.assertIn("agents.mine.timeout_s: must be > 0", errors)
        data = _minimal_data()
        data["agents"] = {"Bad": {"rw": ["x", "{prompt}"]}}
        errors, _warnings = config.validate(data)
        self.assertTrue(
            any("agents.Bad" in e and "must match" in e for e in errors)
        )
        data = _minimal_data()
        data["agents"] = {"mine": {"rw": ["mine", "{prompt}"], "colour": "red"}}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertIn("unknown key 'agents.mine.colour' ignored", warnings)


class Bl64RoleEmptyTest(unittest.TestCase):
    def test_bl64_t1_role_model_effort_empty(self):
        for key in ("model", "effort"):
            for value in ("", "  "):
                data = _minimal_data()
                data["roles"] = {"judge": {"agent": "claude", key: value}}
                errors, _warnings = config.validate(data)
                self.assertIn(
                    "roles.judge.%s: must not be empty" % key, errors
                )

    def test_bl64_t2_non_str_one_error(self):
        data = _minimal_data()
        data["roles"] = {"judge": {"agent": "claude", "model": 5}}
        errors, _warnings = config.validate(data)
        self.assertIn("roles.judge.model: expected str, got int", errors)
        self.assertFalse(
            [e for e in errors if e.startswith("roles.judge.model: must not be empty")]
        )
        self.assertEqual(
            len([e for e in errors if e.startswith("roles.judge.model:")]), 1
        )


class Bl57GateCwdOkTest(unittest.TestCase):
    def test_bl57_t5_gate_cwd_config_ok(self):
        data = _minimal_data()
        data["members"]["api"]["gates"] = {"a": "x", "b": "y"}
        data["members"]["api"]["gate_cwd"] = {"a": "root", "b": "worktree"}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertFalse(
            [w for w in warnings if "gate_cwd" in w]
        )


class Bl57GateCwdErrorsTest(unittest.TestCase):
    def test_bl57_t6_gate_cwd_config_errors(self):
        data = _minimal_data()
        data["members"]["api"]["gate_cwd"] = "root"
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.gate_cwd: expected table, got str", errors
        )
        data = _minimal_data()
        data["members"]["api"]["gates"] = {"a": "x"}
        data["members"]["api"]["gate_cwd"] = {"a": "elsewhere"}
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.gate_cwd.a: expected 'worktree' or 'root'",
            errors,
        )
        data = _minimal_data()
        data["members"]["api"]["gates"] = {"a": "x"}
        data["members"]["api"]["gate_cwd"] = {"zz": "root"}
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.gate_cwd.zz: no such gate in members.api.gates",
            errors,
        )


class Bl56TestClassesConfigTest(unittest.TestCase):
    def test_bl56_t5_config_accepts_test_classes(self):
        data = _minimal_data()
        data["members"]["api"]["test_cmd"] = "gradle test {test_classes}"
        errors, _warnings = config.validate(data)
        self.assertEqual(errors, [])
        data = _minimal_data()
        data["members"]["api"]["test_cmd"] = "gradle test"
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.test_cmd: must contain {tests} or {test_classes}",
            errors,
        )


if __name__ == "__main__":
    unittest.main()
