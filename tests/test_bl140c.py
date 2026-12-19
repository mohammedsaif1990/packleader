"""BL-140c: pl judge run cites source note and brief tree history (audit/198)."""

import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents.template import RunResult
from packleader.judge import run
from tests.support import temp_dir
from tests.test_judge_run import (
    PASS_RAW,
    _git,
    _run_cli,
    _write_repo,
    needs_git,
)


def _commit(tmp, msg):
    _git("add", ".", cwd=tmp)
    _git(
        "-c", "user.email=t@t",
        "-c", "user.name=t",
        "commit", "-q", "-m", msg,
        cwd=tmp,
    )


def _insert_after_first_section_head(text, line):
    lines = text.splitlines()
    for i, item in enumerate(lines):
        if item.startswith("## "):
            lines.insert(i + 1, line)
            break
    return "\n".join(lines) + "\n"


def _head(tmp):
    proc = subprocess.run(
        ["git", "-C", tmp, "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        universal_newlines=True,
    )
    return proc.stdout.strip()


@needs_git
class Bl140cTest(unittest.TestCase):
    def test_t1_history_records_doc_tree(self):
        with temp_dir(prefix="pl-test-bl140c-t1-") as tmp:
            paths = _write_repo(tmp)
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, _ = _run_cli(argv)
            self.assertEqual(code, 0)
            import json

            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            history = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(
                history[-1]["doc_tree"], os.path.realpath(tmp)
            )
            self.assertEqual(history[-1]["doc_tree_head"], _head(tmp))

    def test_t2_cite_fail_names_checkout_and_brief_commit(self):
        with temp_dir(prefix="pl-test-bl140c-t2-") as tmp:
            paths = _write_repo(tmp)
            Path(tmp, "new.txt").write_text(
                "one\ntwo\nthree\nfour\nfive\n", encoding="utf-8"
            )
            _commit(tmp, "add new.txt")
            later = _head(tmp)
            with temp_dir(prefix="pl-test-bl140c-wt-") as wt_parent:
                wtb = Path(wt_parent) / "wtb"
                _git(
                    "worktree", "add", "-q", "--detach",
                    str(wtb), later, cwd=tmp,
                )
                try:
                    doc_text = Path(paths["doc"]).read_text(encoding="utf-8")
                    brief = wtb / "brief.md"
                    brief.write_text(
                        _insert_after_first_section_head(
                            doc_text, "See new.txt:4."
                        ),
                        encoding="utf-8",
                    )
                    argv = [
                        "judge", "run", str(brief),
                        "--source", paths["source"], "--root", tmp,
                        "--ref", "HEAD~1",
                    ]
                    ok_result = RunResult("j1", "DONE", 0, 1.0, False)
                    with mock.patch(
                        "packleader.agents.template.run_and_wait",
                        return_value=ok_result,
                    ), mock.patch(
                        "packleader.jobs.output", return_value=PASS_RAW
                    ):
                        code, out, _ = _run_cli(argv)
                    self.assertEqual(code, 1)
                    self.assertIn(
                        "cite: new.txt not found: cite it with its directory",
                        out,
                    )
                    cite_lines = [
                        line for line in out.splitlines()
                        if line.startswith("cites read from: ")
                    ]
                    self.assertTrue(cite_lines)
                    self.assertTrue(
                        any("(HEAD~1 at " in line for line in cite_lines)
                    )
                    self.assertIn(
                        "lies in the git tree %s at %s, not at "
                        % (os.path.realpath(str(wtb)), later[:12]),
                        out,
                    )
                    self.assertIn("--ref %s" % later[:12], out)
                    self.assertRegex(
                        out.splitlines()[-1],
                        r"^GATE: fail \d+ problems$",
                    )
                finally:
                    subprocess.run(
                        ["git", "-C", tmp, "worktree", "remove",
                         "--force", str(wtb)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    subprocess.run(
                        ["git", "-C", tmp, "worktree", "prune"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )

    def test_t3_same_commit_pass_has_no_note(self):
        with temp_dir(prefix="pl-test-bl140c-t3-") as tmp:
            paths = _write_repo(tmp)
            Path(tmp, "new.txt").write_text(
                "one\ntwo\nthree\nfour\nfive\n", encoding="utf-8"
            )
            _commit(tmp, "add new.txt")
            later = _head(tmp)
            with temp_dir(prefix="pl-test-bl140c-wt-") as wt_parent:
                wtb = Path(wt_parent) / "wtb"
                _git(
                    "worktree", "add", "-q", "--detach",
                    str(wtb), later, cwd=tmp,
                )
                try:
                    doc_text = Path(paths["doc"]).read_text(encoding="utf-8")
                    brief = wtb / "brief.md"
                    brief.write_text(
                        _insert_after_first_section_head(
                            doc_text, "See new.txt:4."
                        ),
                        encoding="utf-8",
                    )
                    argv = [
                        "judge", "run", str(brief),
                        "--source", paths["source"], "--root", tmp,
                        "--ref", later,
                    ]
                    ok_result = RunResult("j1", "DONE", 0, 1.0, False)
                    with mock.patch(
                        "packleader.agents.template.run_and_wait",
                        return_value=ok_result,
                    ), mock.patch(
                        "packleader.jobs.output", return_value=PASS_RAW
                    ):
                        code, out, _ = _run_cli(argv)
                    self.assertEqual(code, 0)
                    self.assertIn("GATE: ok", out)
                    self.assertFalse(
                        any(
                            line.startswith("note: ")
                            for line in out.splitlines()
                        )
                    )
                finally:
                    subprocess.run(
                        ["git", "-C", tmp, "worktree", "remove",
                         "--force", str(wtb)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    subprocess.run(
                        ["git", "-C", tmp, "worktree", "prune"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )

    def test_t4_same_tree_cite_fail_has_no_note(self):
        with temp_dir(prefix="pl-test-bl140c-t4-") as tmp:
            paths = _write_repo(tmp)
            doc_text = Path(paths["doc"]).read_text(encoding="utf-8")
            Path(paths["doc"]).write_text(
                _insert_after_first_section_head(doc_text, "See zz.txt:1."),
                encoding="utf-8",
            )
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(argv)
            self.assertEqual(code, 1)
            self.assertTrue(
                any(
                    line.startswith("cites read from: ")
                    for line in out.splitlines()
                )
            )
            self.assertNotIn("lies in the git tree", out)

    def test_t5_doc_tree_outside_git_tree(self):
        with temp_dir(prefix="pl-test-bl140c-t5-") as tmp:
            _write_repo(tmp)
            with temp_dir(prefix="pl-test-bl140c-plain-") as plain:
                (Path(plain) / "b.md").write_text("hi\n", encoding="utf-8")
                proc = subprocess.run(
                    ["git", "-C", plain, "rev-parse", "--show-toplevel"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if proc.returncode == 0:
                    self.skipTest("plain dir is inside a git tree")
                self.assertEqual(
                    run._doc_tree(str(Path(plain) / "b.md"), tmp),
                    (None, None, False),
                )


if __name__ == "__main__":
    unittest.main()
