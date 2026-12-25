"""Round tip tests for BL-67 (Do 4)."""

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import rules
from tests.support import temp_dir


class Bl67RoundTipTest(unittest.TestCase):
    def test_bl67_t1_render_v4(self):
        self.assertEqual(rules.RULES_VERSION, 12)
        block = rules.render()
        self.assertTrue(
            block.startswith("<!-- packleader:rules begin v12 -->")
        )
        self.assertIn("`pl round <batch_dir> -m ", block)
        self.assertIn("redo a single step", block)
        self.assertIn("Keep tokens low", block)
        self.assertIn("Never upgrade", block)
        self.assertIn("**Done:**", block)

    def test_bl67_t2_upgrade_v3_block(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-round-tip-t2-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(
                    "x\n"
                    + "<!-- packleader:rules begin v3 -->\nold\n"
                    + "<!-- packleader:rules end -->\n"
                    + "y\n"
                )
            self.assertEqual(rules.check(path, block), "outdated")
            self.assertEqual(rules.install(path, block), "updated")
            with open(path, "r", encoding="utf-8", newline="") as handle:
                text = handle.read()
            self.assertEqual(text.count("begin v12"), 1)
            self.assertNotIn("begin v3", text)
            self.assertIn("pl round", text)
            self.assertEqual(text.splitlines().count("x"), 1)
            self.assertEqual(text.splitlines().count("y"), 1)
            self.assertEqual(rules.check(path, block), "ok")

    def test_bl67_t3_tip_on_single_steps(self):
        with mock.patch(
            "packleader.gate.start", return_value=3
        ), mock.patch(
            "packleader.verify.run", return_value=3
        ), mock.patch(
            "packleader.commit.run", return_value=3
        ):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli.main(["gate", "b", "unit"])
            self.assertEqual(rc, 3)
            self.assertEqual(err.getvalue().count("\n"), 1)
            self.assertIn("pl round b -m", err.getvalue())
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli.main(["verify", "b"])
            self.assertEqual(rc, 3)
            self.assertEqual(err.getvalue().count("\n"), 1)
            self.assertIn("pl round b -m", err.getvalue())
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli.main(["commit", "b", "-m", "msg"])
            self.assertEqual(rc, 3)
            self.assertEqual(err.getvalue().count("\n"), 1)
            self.assertIn("pl round b -m", err.getvalue())

    def test_bl67_t4_no_tip_on_round(self):
        with mock.patch(
            "packleader.round_cmd.run", return_value=0
        ):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli.main(["round", "b", "-m", "msg"])
            self.assertEqual(rc, 0)
            self.assertNotIn("tip:", err.getvalue())


if __name__ == "__main__":
    unittest.main()
