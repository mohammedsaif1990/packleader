"""BL-121: `pl put` accepts a brief changed a few lines after its passing judge try."""

import hashlib
import json
import unittest
from pathlib import Path
from unittest import mock

from packleader import config
from packleader.agents.template import RunResult
from packleader.judge import history as _history
from tests.support import temp_dir
from tests.test_judge_run import FAIL_RAW, PASS_RAW, _write_repo
from tests.test_put import _put_setup, _run_cli, needs_git


def _set_edit_lines(repo, limit):
    product = Path(repo) / ".packleader" / "product.toml"
    with open(product, "a", encoding="utf-8", newline="\n") as handle:
        handle.write("\n[judge]\nedit_lines = %d\n" % limit)


def _write_copy(repo, sha, old_bytes):
    hist = Path(repo) / ".packleader" / "judge" / "brief_app_r1" / "history.json"
    _history.doc_copy(hist, sha).write_bytes(old_bytes)


class ConfigEditLinesTest(unittest.TestCase):
    def test_bl121_t1_config_edit_lines(self):
        self.assertEqual(config.judge_edit_lines({}), 0)
        self.assertEqual(
            config.judge_edit_lines({"judge": {"edit_lines": 4}}), 4
        )
        for bad in (True, -1, "3"):
            self.assertEqual(
                config.judge_edit_lines({"judge": {"edit_lines": bad}}), 0
            )
        errors, _ = config.validate({"judge": {"edit_lines": -1}})
        self.assertIn(
            "judge.edit_lines: expected integer 0 or more", errors
        )
        errors, _ = config.validate({"judge": {"edit_lines": True}})
        self.assertIn(
            "judge.edit_lines: expected integer 0 or more", errors
        )
        errors, warnings = config.validate({"judge": {"edit_lines": 0}})
        self.assertEqual(
            [e for e in errors if "edit_lines" in e], []
        )
        self.assertEqual(
            [w for w in warnings if "edit_lines" in w], []
        )


@needs_git
class JudgeKeepsJudgedTextTest(unittest.TestCase):
    def test_bl121_t2_judge_keeps_the_judged_text(self):
        with temp_dir(prefix="pl-test-bl121-judge-") as tmp:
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
            history_path = (
                Path(tmp) / ".packleader" / "judge" / "doc" / "history.json"
            )
            doc_bytes = Path(paths["doc"]).read_bytes()
            want = hashlib.sha1(doc_bytes).hexdigest()
            copy = history_path.parent / ("doc_%s.md" % want)
            self.assertTrue(copy.is_file())
            self.assertEqual(copy.read_bytes(), doc_bytes)
        with temp_dir(prefix="pl-test-bl121-judge-fail-") as tmp:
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
                "packleader.jobs.output", return_value=FAIL_RAW
            ):
                code, _, _ = _run_cli(argv)
            self.assertEqual(code, 1)
            history_dir = Path(tmp) / ".packleader" / "judge" / "doc"
            self.assertEqual(list(history_dir.glob("doc_*.md")), [])


@needs_git
class PutEditLinesTest(unittest.TestCase):
    def test_bl121_t3_small_edit_is_placed(self):
        with temp_dir(prefix="pl-test-bl121-put-") as tmp:
            repo, batch_dir, brief, sha, wt = _put_setup(tmp)
            _set_edit_lines(repo, 2)
            _write_copy(repo, sha, Path(brief).read_bytes())
            Path(brief).write_text(
                "# brief\n\nDo it now.\n", encoding="utf-8"
            )
            code, out, _ = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 0)
            self.assertIn(
                "changed 1 line(s) since its passing judge try (limit 2)",
                out,
            )
            data = json.loads(
                (Path(batch_dir) / "state.json").read_text(encoding="utf-8")
            )
            put_step = data["members"]["app"]["rounds"][0]["steps"]["put"]
            self.assertEqual(put_step["edit_lines"], 1)
            self.assertEqual(put_step["judged_sha1"], sha)
            self.assertEqual(
                (wt / ".packleader" / "run" / "brief_app_r1.md").read_bytes(),
                Path(brief).read_bytes(),
            )

    def test_bl121_t4_big_edit_is_refused(self):
        with temp_dir(prefix="pl-test-bl121-put-") as tmp:
            repo, batch_dir, brief, sha, _wt = _put_setup(tmp)
            _set_edit_lines(repo, 1)
            _write_copy(repo, sha, Path(brief).read_bytes())
            Path(brief).write_text(
                "# brief v2\n\nDo it now.\n", encoding="utf-8"
            )
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "changed 2 lines since its last judge try (limit 1)", err
            )
            self.assertFalse((Path(batch_dir) / "state.json").exists())

    def test_bl121_t5_no_limit_or_no_copy_keeps_the_old_refusal(self):
        with temp_dir(prefix="pl-test-bl121-put-") as tmp:
            repo, batch_dir, brief, sha, _wt = _put_setup(tmp)
            _set_edit_lines(repo, 0)
            _write_copy(repo, sha, Path(brief).read_bytes())
            Path(brief).write_text(
                "# brief\n\nDo it now.\n", encoding="utf-8"
            )
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "%s changed since its last judge try; judge it again"
                % Path(brief).name,
                err,
            )
        with temp_dir(prefix="pl-test-bl121-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            _set_edit_lines(repo, 3)
            Path(brief).write_text(
                "# brief\n\nDo it now.\n", encoding="utf-8"
            )
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "%s changed since its last judge try; judge it again"
                % Path(brief).name,
                err,
            )

    def test_bl121_t6_unchanged_put_records_nothing_new(self):
        with temp_dir(prefix="pl-test-bl121-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            _set_edit_lines(repo, 2)
            code, _, _ = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 0)
            data = json.loads(
                (Path(batch_dir) / "state.json").read_text(encoding="utf-8")
            )
            put_step = data["members"]["app"]["rounds"][0]["steps"]["put"]
            self.assertIn("dest", put_step)
            self.assertNotIn("edit_lines", put_step)


if __name__ == "__main__":
    unittest.main()
