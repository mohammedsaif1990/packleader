"""BL-141c: pl judge run from a linked worktree finds the product root."""

import os
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents.template import RunResult
from tests.support import temp_dir
from tests.test_judge_run import _git, _run_cli, _write_repo, PASS_RAW, needs_git


def _untracked_main(tmp):
    paths = _write_repo(tmp)
    _git("rm", "-r", "-q", "--cached", ".packleader", cwd=tmp)
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "untrack",
        cwd=tmp,
    )
    return paths


def _add_worktree(tmp, other):
    wt = os.path.join(other, "wt")
    _git("worktree", "add", "-q", "-b", "br", wt, cwd=tmp)
    return wt


@needs_git
class WorktreeUsesMainRootTest(unittest.TestCase):
    def test_t1_worktree_without_product_toml_uses_main(self):
        with temp_dir(prefix="pl-test-bl141c-") as tmp:
            with temp_dir(prefix="pl-test-bl141c-") as other:
                paths = _untracked_main(tmp)
                wt = _add_worktree(tmp, other)
                argv = [
                    "judge",
                    "run",
                    paths["doc"],
                    "--source",
                    paths["source"],
                    "--root",
                    wt,
                ]
                ok_result = RunResult("j1", "DONE", 0, 1.0, False)
                with mock.patch(
                    "packleader.agents.template.run_and_wait",
                    return_value=ok_result,
                ), mock.patch(
                    "packleader.jobs.output", return_value=PASS_RAW
                ):
                    code, out, err = _run_cli(argv)
                self.assertEqual(code, 0)
                self.assertIn("judge try 1 of at least 3", out)
                self.assertIn("using the product root", err)
                self.assertEqual(
                    len(
                        list(
                            (Path(tmp) / ".packleader" / "judge").glob(
                                "doc*/history.json"
                            )
                        )
                    ),
                    1,
                )
                self.assertFalse((Path(wt) / ".packleader" / "judge").exists())


@needs_git
class WorktreeWithOwnProductTomlTest(unittest.TestCase):
    def test_t2_worktree_with_product_toml_uses_itself(self):
        with temp_dir(prefix="pl-test-bl141c-") as tmp:
            with temp_dir(prefix="pl-test-bl141c-") as other:
                paths = _write_repo(tmp)
                wt = _add_worktree(tmp, other)
                argv = [
                    "judge",
                    "run",
                    paths["doc"],
                    "--source",
                    paths["source"],
                    "--root",
                    wt,
                ]
                ok_result = RunResult("j1", "DONE", 0, 1.0, False)
                with mock.patch(
                    "packleader.agents.template.run_and_wait",
                    return_value=ok_result,
                ), mock.patch(
                    "packleader.jobs.output", return_value=PASS_RAW
                ):
                    code, _out, err = _run_cli(argv)
                self.assertEqual(code, 0)
                self.assertNotIn("using the product root", err)
                self.assertEqual(
                    len(
                        list(
                            (Path(tmp) / ".packleader" / "judge").glob(
                                "doc*/history.json"
                            )
                        )
                    ),
                    1,
                )
                self.assertFalse((Path(wt) / ".packleader" / "judge").exists())


@needs_git
class WorktreeMainMissingProductTomlTest(unittest.TestCase):
    def test_t3_neither_checkout_has_product_toml(self):
        with temp_dir(prefix="pl-test-bl141c-") as tmp:
            with temp_dir(prefix="pl-test-bl141c-") as other:
                paths = _untracked_main(tmp)
                os.remove(
                    os.path.join(tmp, ".packleader", "product.toml")
                )
                wt = _add_worktree(tmp, other)
                argv = [
                    "judge",
                    "run",
                    paths["doc"],
                    "--source",
                    paths["source"],
                    "--root",
                    wt,
                ]
                code, _out, err = _run_cli(argv)
                self.assertEqual(code, 2)
                self.assertIn("not found", err)
                self.assertNotIn("using the product root", err)


@needs_git
class NonGitRootTest(unittest.TestCase):
    def test_t4_root_outside_git(self):
        with temp_dir(prefix="pl-test-bl141c-") as tmp:
            doc = os.path.join(tmp, "doc.md")
            source = os.path.join(tmp, "source.md")
            Path(doc).write_text("notes\n", encoding="utf-8")
            Path(source).write_text("source\n", encoding="utf-8")
            code, _out, err = _run_cli(
                ["judge", "run", doc, "--source", source, "--root", tmp]
            )
            self.assertEqual(code, 2)
            self.assertIn("not found", err)


if __name__ == "__main__":
    unittest.main()
