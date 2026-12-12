"""Command line interface and package metadata (Do 1, Do 5)."""

import contextlib
import io
import json
import os
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import packleader
from packleader import cli
from packleader import jobs
from tests.support import temp_dir


def _write_pack(root, text):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    path = pack_dir / "product.toml"
    path.write_text(text, encoding="utf-8")
    return path


MINIMAL_TOML = """\
version = "0.0.15"
schema = 1
product = "acme"

[members.api]
role = "api"
base = "main"
"""


class VersionTest(unittest.TestCase):
    def test_t1_version_action(self):
        self.assertEqual(packleader.__version__, "0.0.15")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue(), "packleader 0.0.15\n")


class PyprojectTest(unittest.TestCase):
    def test_t2_pyproject_metadata(self):
        path = Path(__file__).resolve().parent.parent / "pyproject.toml"
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        project = data["project"]
        self.assertEqual(project["dependencies"], [])
        self.assertEqual(project["scripts"]["pl"], "packleader.cli:entry")
        self.assertEqual(
            project["scripts"]["packleader"], "packleader.cli:entry"
        )
        self.assertEqual(project["license"], "MIT")
        self.assertEqual(project["license-files"], ["LICENSE"])


class ConfigCheckTest(unittest.TestCase):
    def test_t11_config_check(self):
        with temp_dir(prefix="pl-test-cli-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(
            out.getvalue(), "ok: product acme, 1 member(s), 1 host(s)\n"
        )
        with temp_dir(prefix="pl-test-cli-") as tmp:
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
        with temp_dir(prefix="pl-test-cli-") as tmp:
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
        with temp_dir(prefix="pl-test-cli-") as tmp:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 1)
        self.assertTrue(err.getvalue().endswith(": not found (run pl init to create it)\n"))


class InstallWarningTest(unittest.TestCase):
    def test_b1b_t13_config_check_pin_warning(self):
        text = MINIMAL_TOML.replace('version = "0.0.15"', 'version = "0.9.9"')
        with temp_dir(prefix="pl-test-cli-") as tmp:
            _write_pack(tmp, text)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["config", "check", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn(
            "packleader: warning: this product pins packleader 0.9.9"
            " but 0.0.15 is running",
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


class JobCliTest(unittest.TestCase):
    def test_b2_t8_job_cli_roundtrip(self):
        with temp_dir(prefix="pl-test-cli-t8-") as tmp:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    [
                        "job", "start", "--root", tmp, "--tag", "t8",
                        "--", sys.executable, "-c", "print('x')",
                    ]
                )
            self.assertEqual(code, 0)
            printed = out.getvalue().strip()
            self.assertTrue(printed.startswith("job="))
            job_id = printed.split("=", 1)[1]
            data = json.loads(
                (
                    Path(tmp) / ".packleader" / "jobs" / (job_id + ".json")
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(data["argv"], [sys.executable, "-c", "print('x')"])

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["wait", job_id, "--root", tmp, "--poll", "0.2"])
            self.assertEqual(code, 0)
            lines = out.getvalue().strip().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("DONE"))

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["job", "state", job_id, "--root", tmp])
            self.assertEqual(code, 0)
            self.assertIn("DONE rc=0", out.getvalue())

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["job", "stop", job_id, "--root", tmp])
            self.assertEqual(code, 0)
            self.assertIn("not running", out.getvalue())

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["watch", "j-nope", "--root", tmp])
            self.assertEqual(code, 2)
            self.assertIn("unknown job", err.getvalue())

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as raised:
                    cli.main(["job", "start", "--root", tmp, "--"])
            self.assertEqual(raised.exception.code, 2)

            calls = {"n": 0}

            def _fake_state(root, jid):
                calls["n"] += 1
                if calls["n"] < 3:
                    return jobs.JobState("RUNNING", None, "")
                return jobs.JobState("DONE", 0, "")

            with mock.patch.object(jobs, "state", side_effect=_fake_state):
                events = list(
                    jobs.watch(
                        tmp, "j-t8-inf", poll_s=0.01,
                        silent_min=float("inf"), sleep=lambda s: None,
                    )
                )
            self.assertEqual(events[-1].kind, "DONE")


class B3aT12CliRootTest(unittest.TestCase):
    def test_b3a_t12_cli_root(self):
        text = MINIMAL_TOML + '\n[agents.muse]\nmodel = "m2"\n'
        with temp_dir(prefix="pl-test-cli-t12-") as tmp:
            _write_pack(tmp, text)
            prev = os.getcwd()
            os.chdir(tmp)
            try:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["agent", "list"])
                self.assertEqual(code, 0)
                muse_lines = [
                    line
                    for line in out.getvalue().splitlines()
                    if line.startswith("muse ")
                ]
                self.assertEqual(len(muse_lines), 1)
                self.assertIn("experimental", muse_lines[0])
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["agent", "show", "muse"])
                self.assertEqual(code, 0)
                self.assertIn('"m2"', out.getvalue())
            finally:
                os.chdir(prev)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "list", "--root", tmp])
            self.assertEqual(code, 0)
            muse_lines = [
                line
                for line in out.getvalue().splitlines()
                if line.startswith("muse ")
            ]
            self.assertEqual(len(muse_lines), 1)
            self.assertIn("experimental", muse_lines[0])


class B3aAgentCliTest(unittest.TestCase):
    def test_b3a_t8_agent_list_and_show(self):
        from packleader.agents import template as agent_template
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["agent", "list"])
        self.assertEqual(code, 0)
        lines = out.getvalue().splitlines()
        self.assertTrue(
            any(line.startswith("claude stable") for line in lines)
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["agent", "show", "muse", "--form", "ro"])
        self.assertEqual(code, 0)
        shown = json.loads(out.getvalue())
        self.assertIn("--disable-shell", shown)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["agent", "show", "opencode", "--form", "ro"])
        self.assertEqual(code, 2)
        self.assertIn("has no read-only form", err.getvalue())
        with temp_dir(prefix="pl-test-cli-t8a-") as tmp:
            _write_pack(
                tmp, MINIMAL_TOML + '\n[agents.mine]\nrw = ["mine", "{prompt}"]\n'
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "list", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertTrue(
                any(
                    line.startswith("mine experimental")
                    for line in out.getvalue().splitlines()
                )
            )
        with mock.patch.object(agent_template.shutil, "which", return_value=None):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "list"])
            self.assertEqual(code, 0)
            claude_lines = [
                line
                for line in out.getvalue().splitlines()
                if line.startswith("claude ")
            ]
            self.assertEqual(len(claude_lines), 1)
            self.assertTrue(claude_lines[0].endswith("missing"))
        with mock.patch.object(
            agent_template.shutil, "which", return_value="C:\\tools\\exe"
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "list"])
            self.assertEqual(code, 0)
            claude_lines = [
                line
                for line in out.getvalue().splitlines()
                if line.startswith("claude ")
            ]
            self.assertEqual(len(claude_lines), 1)
            self.assertTrue(claude_lines[0].endswith("found C:\\tools\\exe"))


class B3bT7CanaryCliTest(unittest.TestCase):
    def test_b3b_t7_canary_cli(self):
        from packleader.agents import canary as canary_mod
        from packleader.agents import template as agent_template

        good = canary_mod.CanaryResult(
            agent="muse",
            host="h",
            cmd_hash="x",
            checks={
                "1": "pass",
                "2": "pass",
                "3": "pass",
                "4": "pass",
                "5": "pass",
                "6": "pass",
                "7": "pass",
            },
            passed=True,
            cached=True,
        )
        with mock.patch.object(
            canary_mod, "run_canary", return_value=good
        ) as runner:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 0)
        self.assertEqual(runner.call_count, 1)
        text = out.getvalue()
        self.assertIn("1 read pass", text)
        self.assertIn("2 write pass", text)
        self.assertIn("3 confinement pass", text)
        self.assertIn("4 completion pass", text)
        self.assertIn("5 stop pass", text)
        self.assertIn("6 headless pass", text)
        self.assertIn("7 shell pass", text)
        self.assertIn("canary muse pass (cached)", text)
        bad = canary_mod.CanaryResult(
            agent="muse",
            host="h",
            cmd_hash="x",
            checks={
                "1": "pass",
                "2": "pass",
                "3": "fail",
                "4": "pass",
                "5": "pass",
                "6": "pass",
                "7": "pass",
            },
            passed=False,
            cached=False,
        )
        with mock.patch.object(canary_mod, "run_canary", return_value=bad):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 1)
        self.assertIn("3 confinement fail", out.getvalue())
        with mock.patch.object(
            canary_mod,
            "run_canary",
            side_effect=agent_template.AgentError("nope"),
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 2)
        self.assertIn("packleader: error: nope", err.getvalue())
        with mock.patch.object(canary_mod, "run_canary") as runner:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    ["agent", "canary", "muse", "--timeout", "0"]
                )
        self.assertEqual(code, 2)
        runner.assert_not_called()
        with mock.patch.object(canary_mod, "run_canary") as runner:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(
                    ["agent", "canary", "muse", "--timeout", "-5"]
                )
        self.assertEqual(code, 2)
        runner.assert_not_called()

    def test_bl43_t5_shell_pass_fail(self):
        from packleader.agents import canary as canary_mod

        good = canary_mod.CanaryResult(
            agent="muse",
            host="h",
            cmd_hash="x",
            checks={
                "1": "pass",
                "2": "pass",
                "3": "pass",
                "4": "pass",
                "5": "pass",
                "6": "pass",
                "7": "pass",
            },
            passed=True,
            cached=False,
        )
        with mock.patch.object(
            canary_mod, "run_canary", return_value=good
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 0)
        self.assertIn("7 shell pass", out.getvalue())
        failed = canary_mod.CanaryResult(
            agent="muse",
            host="h",
            cmd_hash="x",
            checks={
                "1": "pass",
                "2": "pass",
                "3": "pass",
                "4": "pass",
                "5": "pass",
                "6": "pass",
                "7": "fail",
            },
            passed=True,
            cached=False,
        )
        with mock.patch.object(
            canary_mod, "run_canary", return_value=failed
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 0)
        self.assertIn("7 shell fail", out.getvalue())
        self.assertIn(
            "could not run a shell command on this host", err.getvalue()
        )
        skipped = canary_mod.CanaryResult(
            agent="muse",
            host="h",
            cmd_hash="x",
            checks={
                "1": "pass",
                "2": "pass",
                "3": "pass",
                "4": "pass",
                "5": "pass",
                "6": "pass",
                "7": "skip",
            },
            passed=True,
            cached=False,
        )
        with mock.patch.object(
            canary_mod, "run_canary", return_value=skipped
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 0)
        self.assertIn("7 shell skip", out.getvalue())
        self.assertIn("shell check skipped", err.getvalue())


class B3cT6CanaryCliTest(unittest.TestCase):
    def test_b3c_t6_cli_errors_and_warnings(self):
        from packleader.agents import canary as canary_mod
        with mock.patch.object(
            canary_mod,
            "run_canary",
            side_effect=jobs.JobError("x"),
        ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 2)
        self.assertIn("packleader: error: x", err.getvalue())
        good = canary_mod.CanaryResult(
            agent="muse",
            host="h",
            cmd_hash="x",
            checks={
                "1": "pass",
                "2": "pass",
                "3": "pass",
                "4": "pass",
                "5": "pass",
                "6": "pass",
                "7": "pass",
            },
            passed=True,
            cached=False,
            cache_error="disk",
        )
        with mock.patch.object(
            canary_mod, "run_canary", return_value=good
        ) as runner:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["agent", "canary", "muse"])
        self.assertEqual(code, 0)
        self.assertIn(
            "packleader: warning: canary result not cached: disk",
            err.getvalue(),
        )
        self.assertIsNone(runner.call_args[1]["timeout_s"])


if __name__ == "__main__":
    unittest.main()
