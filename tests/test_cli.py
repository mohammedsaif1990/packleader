"""Command line interface and package metadata (Do 1, Do 5)."""

import contextlib
import io
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import packleader
from packleader import cli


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


class VersionTest(unittest.TestCase):
    def test_t1_version_action(self):
        self.assertEqual(packleader.__version__, "0.0.1")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue(), "packleader 0.0.1\n")


class PyprojectTest(unittest.TestCase):
    def test_t2_pyproject_metadata(self):
        path = Path(__file__).resolve().parent.parent / "pyproject.toml"
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        project = data["project"]
        self.assertEqual(project["dependencies"], [])
        self.assertEqual(project["scripts"]["pl"], "packleader.cli:main")
        self.assertEqual(
            project["scripts"]["packleader"], "packleader.cli:main"
        )
        self.assertEqual(project["license"], "MIT")
        self.assertEqual(project["license-files"], ["LICENSE"])


class ConfigCheckTest(unittest.TestCase):
    def test_t11_config_check(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-cli-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(
            out.getvalue(), "ok: product acme, 1 member(s), 1 host(s)\n"
        )
        with tempfile.TemporaryDirectory(prefix="pl-test-cli-") as tmp:
            _write_pack(tmp, MINIMAL_TOML.replace("schema = 1", "schema = 2"))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 1)
        self.assertIn(
            "packleader: error: schema: unsupported schema 2", err.getvalue()
        )
        extra = MINIMAL_TOML.replace(
            'base = "main"', 'base = "main"\ncolour = "red"'
        )
        with tempfile.TemporaryDirectory(prefix="pl-test-cli-") as tmp:
            _write_pack(tmp, extra)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn(
            "packleader: warning: unknown key 'members.api.colour' ignored",
            err.getvalue(),
        )


class NoCommandTest(unittest.TestCase):
    def test_t12_no_command_shows_banner_and_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("plan. judge. build. prove.", text)
        self.assertIn("usage: pl", text)


class MissingFileCliTest(unittest.TestCase):
    def test_t17_missing_file_cli(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-cli-") as tmp:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 1)
        self.assertTrue(err.getvalue().endswith(": not found (run pl setup)\n"))


class InstallWarningTest(unittest.TestCase):
    def test_b1b_t13_config_check_pin_warning(self):
        text = MINIMAL_TOML.replace('version = "0.0.1"', 'version = "0.9.9"')
        with tempfile.TemporaryDirectory(prefix="pl-test-cli-") as tmp:
            _write_pack(tmp, text)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn(
            "packleader: warning: this product pins packleader 0.9.9"
            " but 0.0.1 is running",
            err.getvalue(),
        )


class ConfigNoSubcommandTest(unittest.TestCase):
    def test_b1b_t17_config_without_subcommand_fails(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["config"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("usage: pl config", err.getvalue())


class VersionMatchTest(unittest.TestCase):
    def test_b1b_t18_pyproject_version_matches(self):
        path = Path(__file__).resolve().parent.parent / "pyproject.toml"
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        self.assertEqual(data["project"]["version"], packleader.__version__)


if __name__ == "__main__":
    unittest.main()
