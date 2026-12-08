"""Agent location lines for `pl agent list` (BL-30b, round 1)."""

import contextlib
import io
import unittest
from unittest import mock

from packleader import cli
from packleader import config
from packleader.agents import template as agent_template
from tests.support import temp_dir
from tests.test_cli import _write_pack, MINIMAL_TOML


class BL30bFoundPathTest(unittest.TestCase):
    def test_bl30b_t1_found_path(self):
        with temp_dir(prefix="pl-test-bl30b-t1-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            with mock.patch.object(
                agent_template.shutil,
                "which",
                return_value="/opt/bin/claude",
            ):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(
                    out
                ), contextlib.redirect_stderr(err):
                    code = cli.main(["agent", "list", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn(
            "claude stable found /opt/bin/claude",
            out.getvalue().splitlines(),
        )


class BL30bRemoteAgentTest(unittest.TestCase):
    def test_bl30b_t2_remote_agent(self):
        text = (
            MINIMAL_TOML
            + '\n[hosts.box]\nssh = "box"\nwork_root = "/w"\n'
            + 'os = "linux"\n'
            + '\n[agents.muse]\nhost = "box"\n'
        )
        with temp_dir(prefix="pl-test-bl30b-t2-") as tmp:
            _write_pack(tmp, text)

            def _which(exe, *args, **kwargs):
                if exe == "muse":
                    self.fail("local lookup for a remote agent exe")
                return None

            with mock.patch.object(
                agent_template.shutil, "which", side_effect=_which
            ):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(
                    out
                ), contextlib.redirect_stderr(err):
                    code = cli.main(["agent", "list", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn(
            "muse experimental remote box", out.getvalue().splitlines()
        )


class BL30bHostValidationTest(unittest.TestCase):
    def test_bl30b_t3_unknown_host(self):
        text = (
            MINIMAL_TOML
            + '\n[agents.mine]\nrw = ["mine", "{prompt}"]\n'
            + 'host = "nowhere"\n'
        )
        with temp_dir(prefix="pl-test-bl30b-t3a-") as tmp:
            _write_pack(tmp, text)
            loaded = config.load(tmp)
        self.assertIn(
            "agents.mine.host: unknown host 'nowhere'", loaded.errors
        )

    def test_bl30b_t3_local_host(self):
        text = (
            MINIMAL_TOML
            + '\n[agents.mine]\nrw = ["mine", "{prompt}"]\n'
            + 'host = "local"\n'
        )
        with temp_dir(prefix="pl-test-bl30b-t3b-") as tmp:
            _write_pack(tmp, text)
            loaded = config.load(tmp)
        self.assertEqual(loaded.errors, [])
        self.assertIsNone(agent_template.resolve("mine", loaded.data).host)


if __name__ == "__main__":
    unittest.main()
