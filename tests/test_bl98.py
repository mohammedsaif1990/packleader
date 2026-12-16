"""Spark round 1 (BL-98): init writes a usable config; config check names gaps."""

import contextlib
import io
import unittest
from pathlib import Path

import packleader
from packleader import cli, config
from packleader.agents import fallback, template
from tests.support import temp_dir


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return (code, out.getvalue(), err.getvalue())


def _pack(root):
    return Path(root) / ".packleader" / "product.toml"


class Bl98Test(unittest.TestCase):
    def test_bl98_t1_init_writes_implementer_role(self):
        with temp_dir(prefix="pl-test-bl98-") as tmp:
            code, out, err = _run(
                ["init", "--root", tmp, "--product", "shop",
                 "--member", "app:implementer"]
            )
            self.assertEqual(code, 0)
            loaded = config.load(tmp)
            self.assertEqual(loaded.errors, [])
            self.assertEqual(loaded.warnings, [])
            self.assertEqual(
                loaded.data["roles"], {"implementer": {"agent": "claude"}}
            )
            self.assertEqual(
                fallback.chain(loaded.data, "implementer")[0][0], "claude"
            )
            text = _pack(tmp).read_text(encoding="utf-8")
            self.assertEqual(text.count("[roles.implementer]"), 1)
            self.assertNotIn("# [roles.implementer]", text)

    def test_bl98_t2_init_member_examples(self):
        with temp_dir(prefix="pl-test-bl98-") as tmp:
            code, out, err = _run(
                ["init", "--root", tmp, "--product", "demo",
                 "--member", "api:server",
                 "--member", "web:client:develop"]
            )
            self.assertEqual(code, 0)
            text = _pack(tmp).read_text(encoding="utf-8")
            self.assertEqual(
                text.count(
                    '# gates = { test = "python -m unittest discover -s tests" }'
                ),
                2,
            )
            self.assertEqual(
                text.count('# test_cmd = "python -m unittest {tests}"'), 2
            )
            self.assertEqual(
                config.load(tmp).data["members"]["api"],
                {"role": "server", "base": "main"},
            )
            text = text.replace("# gates = ", "gates = ").replace(
                "# test_cmd = ", "test_cmd = "
            )
            _pack(tmp).write_text(text, encoding="utf-8", newline="\n")
            loaded = config.load(tmp)
            self.assertEqual(loaded.errors, [])
            self.assertEqual(
                loaded.data["members"]["web"]["test_cmd"],
                "python -m unittest {tests}",
            )

    def test_bl98_t3_notes(self):
        role = (
            'roles.implementer is not set: pl implement needs it '
            '(add [roles.implementer] with agent = "claude")'
        )
        cmd = (
            "members.%s.test_cmd is not set: pl verify needs it "
            "to run the new tests on the base commit "
            '(example: test_cmd = "python -m unittest {tests}")'
        )
        self.assertEqual(
            config.notes(
                {"members": {"b": {"role": "x"},
                             "a": {"role": "y", "test_cmd": ""}}}
            ),
            [role, cmd % "b", cmd % "a"],
        )
        self.assertEqual(
            config.notes(
                {"roles": {"implementer": {"agent": "claude"}},
                 "members": {"a": {"test_cmd": "run {tests}"}}}
            ),
            [],
        )
        self.assertEqual(
            config.notes({"roles": {"implementer": {"agent": "  "}}}), [role]
        )
        self.assertEqual(config.notes(None), [])
        self.assertEqual(
            config.notes({"roles": 3, "members": []}), [role]
        )
        self.assertEqual(
            config.notes({"members": {"a": 5}}), [role]
        )

    def test_bl98_t4_config_check_prints_notes(self):
        text = (
            'version = "%s"\nschema = 1\nproduct = "acme"\n\n'
            '[members.api]\nrole = "api"\nbase = "main"\n'
            % packleader.__version__
        )
        with temp_dir(prefix="pl-test-bl98-") as tmp:
            _pack(tmp).parent.mkdir(parents=True, exist_ok=True)
            _pack(tmp).write_text(text, encoding="utf-8", newline="\n")
            code, out, err = _run(["config", "check", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(
                out, "ok: product acme, 1 member(s), 1 host(s)\n"
            )
            lines = err.splitlines()
            role_lines = [
                line
                for line in lines
                if line.startswith(
                    "packleader: note: roles.implementer is not set"
                )
            ]
            cmd_lines = [
                line
                for line in lines
                if line.startswith(
                    "packleader: note: members.api.test_cmd is not set"
                )
            ]
            self.assertTrue(role_lines)
            self.assertTrue(cmd_lines)
            self.assertLess(
                lines.index(role_lines[0]), lines.index(cmd_lines[0])
            )
            fixed = text.replace(
                '[members.api]\nrole = "api"\nbase = "main"\n',
                '[members.api]\nrole = "api"\nbase = "main"\n'
                'test_cmd = "python -m unittest {tests}"\n'
                '\n[roles.implementer]\nagent = "claude"\n',
            )
            _pack(tmp).write_text(fixed, encoding="utf-8", newline="\n")
            code, out, err = _run(["config", "check", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertNotIn("packleader: note:", err)
            broken = fixed.replace("schema = 1", "schema = 2")
            _pack(tmp).write_text(broken, encoding="utf-8", newline="\n")
            code, out, err = _run(["config", "check", "--root", tmp])
            self.assertEqual(code, 1)
            self.assertNotIn("packleader: note:", err)

    def test_bl98_t5_new_pack_has_one_note(self):
        with temp_dir(prefix="pl-test-bl98-") as tmp:
            code, out, err = _run(
                ["init", "--root", tmp, "--product", "shop",
                 "--member", "app:implementer"]
            )
            self.assertEqual(code, 0)
            code, out, err = _run(["config", "check", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(err.count("packleader: note:"), 1)
            line = next(
                line
                for line in err.splitlines()
                if "packleader: note:" in line
            )
            self.assertTrue(
                line.startswith(
                    "packleader: note: members.app.test_cmd is not set"
                )
            )

    def test_bl98_t6_chain_message(self):
        with self.assertRaises(template.AgentError) as raised:
            fallback.chain({}, "implementer")
        self.assertEqual(
            str(raised.exception),
            "roles.implementer is not set "
            '(add [roles.implementer] with agent = "claude" '
            "to .packleader/product.toml)",
        )
        with self.assertRaises(template.AgentError) as raised:
            fallback.chain({"roles": {}}, "judge")
        self.assertEqual(
            str(raised.exception),
            "roles.judge is not set "
            '(add [roles.judge] with agent = "claude" '
            "to .packleader/product.toml)",
        )


if __name__ == "__main__":
    unittest.main()
