"""Notes-paths tests for BL-34 (Do 1-2)."""

import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import rules
from tests.support import temp_dir


class NotesPathsTest(unittest.TestCase):
    def test_bl34_t1_defaults_env_and_args(self):
        self.assertEqual(
            rules.notes_paths(environ={}),
            (rules.DEFAULT_PL_NOTES, rules.DEFAULT_RH_NOTES),
        )
        self.assertEqual(
            rules.notes_paths(
                environ={
                    "PACKLEADER_PL_NOTES": "A.md",
                    "PACKLEADER_RH_NOTES": "B.md",
                }
            ),
            ("A.md", "B.md"),
        )
        self.assertEqual(
            rules.notes_paths(environ={"PACKLEADER_RH_NOTES": "  "}),
            (rules.DEFAULT_PL_NOTES, rules.DEFAULT_RH_NOTES),
        )
        self.assertEqual(
            rules.notes_paths(environ={"PACKLEADER_PL_NOTES": "  "}),
            (rules.DEFAULT_PL_NOTES, rules.DEFAULT_RH_NOTES),
        )
        self.assertEqual(
            rules.notes_paths(
                environ={
                    "PACKLEADER_PL_NOTES": "  A.md  ",
                    "PACKLEADER_RH_NOTES": "  B.md  ",
                }
            ),
            ("A.md", "B.md"),
        )
        self.assertEqual(
            rules.notes_paths(
                "P.md",
                "R.md",
                environ={
                    "PACKLEADER_PL_NOTES": "A.md",
                    "PACKLEADER_RH_NOTES": "B.md",
                },
            ),
            ("P.md", "R.md"),
        )
        self.assertEqual(
            rules.notes_paths(
                "",
                None,
                environ={
                    "PACKLEADER_PL_NOTES": "A.md",
                    "PACKLEADER_RH_NOTES": "B.md",
                },
            ),
            ("", "B.md"),
        )
        with mock.patch.dict(
            os.environ,
            {"PACKLEADER_PL_NOTES": "E.md", "PACKLEADER_RH_NOTES": "F.md"},
        ):
            self.assertEqual(rules.notes_paths(), ("E.md", "F.md"))


class ShowEnvTest(unittest.TestCase):
    def test_bl34_t2_show_env_and_flag(self):
        with mock.patch.dict(
            os.environ, {"PACKLEADER_RH_NOTES": "X/BACKLOG.md"}
        ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["rules", "show"])
            self.assertEqual(code, 0)
            self.assertIn("X/BACKLOG.md", out.getvalue())
            self.assertIn(rules.DEFAULT_PL_NOTES, out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(
                    ["rules", "show", "--rh-notes", "Y.md"]
                )
            self.assertEqual(code, 0)
            self.assertIn("Y.md", out.getvalue())
            self.assertNotIn("X/BACKLOG.md", out.getvalue())


class InstallCheckEnvTest(unittest.TestCase):
    def test_bl34_t3_install_check_env(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            os.environ["PACKLEADER_RH_NOTES"] = "X/BACKLOG.md"
            with temp_dir(prefix="pl-test-notes-paths-t3-") as tmp:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
                    err
                ):
                    code = cli.main(["rules", "install", "--root", tmp])
                self.assertEqual(code, 0)
                text = (Path(tmp) / "CLAUDE.md").read_text(encoding="utf-8")
                self.assertIn("X/BACKLOG.md", text)
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
                    err
                ):
                    code = cli.main(["rules", "check", "--root", tmp])
                self.assertEqual(code, 0)
                self.assertIn("ok:", out.getvalue())
                os.environ.pop("PACKLEADER_RH_NOTES", None)
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
                    err
                ):
                    code = cli.main(["rules", "check", "--root", tmp])
                self.assertEqual(code, 1)
                self.assertIn("outdated", err.getvalue())


if __name__ == "__main__":
    unittest.main()
