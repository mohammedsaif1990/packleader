"""BL-105: each judge run reads its own prompt file."""

import os
import re
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents.template import AgentError, RunResult
from packleader.judge.run import RUN_PROMPT
from tests.support import temp_dir
from tests.test_judge_run import (
    PASS_RAW,
    _clean_doc,
    _run_cli,
    _write_repo,
    _wt_names,
    needs_git,
)


def _name(prompt):
    return re.search(r"\.pl-judge-prompt[0-9a-f-]*\.md", prompt).group(0)


def _left(tmp):
    wt = _wt_names(tmp)[0]
    names = os.listdir(str(Path(tmp) / ".packleader" / "judge" / "wt" / wt))
    return sorted(
        [name for name in names if name.startswith(".pl-judge-prompt")]
    )


def _argv(paths, doc):
    return ["judge", "run", doc, "--source", paths["source"], "--root", paths["root"]]


@needs_git
class Bl105Test(unittest.TestCase):
    def test_bl105_t1_run_has_its_own_prompt_file(self):
        with temp_dir(prefix="pl-test-bl105-") as tmp:
            paths = _write_repo(tmp)
            seen = {}

            def fake(root, tpl, mode, **kw):
                seen["prompt"] = kw["prompt"]
                seen["name"] = _name(kw["prompt"])
                seen["text"] = (
                    Path(kw["workdir"]) / _name(kw["prompt"])
                ).read_text(encoding="utf-8")
                return RunResult("j1", "DONE", 0, 1.0, False)

            with mock.patch(
                "packleader.agents.template.run_and_wait", side_effect=fake
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, err = _run_cli(_argv(paths, paths["doc"]))
            self.assertEqual(code, 0)
            self.assertRegex(
                seen["name"], r"^\.pl-judge-prompt-[0-9a-f]{12}\.md$"
            )
            self.assertEqual(seen["prompt"], RUN_PROMPT % seen["name"])
            self.assertEqual(
                seen["text"],
                (
                    Path(tmp) / ".packleader" / "judge" / "doc" / "prompt_t1.md"
                ).read_text(encoding="utf-8"),
            )
            self.assertEqual(_left(tmp), [])

    def test_bl105_t2_a_second_run_does_not_replace_the_first_prompt(self):
        with temp_dir(prefix="pl-test-bl105-") as tmp:
            paths = _write_repo(tmp)
            doc2 = str(Path(tmp) / "doc2.md")
            Path(doc2).write_text(
                _clean_doc() + "Second document marker.\n",
                encoding="utf-8",
                newline="\n",
            )
            seen = {}

            def fake(root, tpl, mode, **kw):
                if "a" not in seen:
                    seen["a"] = _name(kw["prompt"])
                    seen["before"] = (
                        Path(kw["workdir"]) / _name(kw["prompt"])
                    ).read_text(encoding="utf-8")
                    inner_code, _, _ = _run_cli(_argv(paths, doc2))
                    seen["code_b"] = inner_code
                    seen["after"] = (
                        Path(kw["workdir"]) / _name(kw["prompt"])
                    ).read_text(encoding="utf-8")
                    return RunResult("j1", "DONE", 0, 1.0, False)
                seen["b"] = _name(kw["prompt"])
                seen["b_text"] = (
                    Path(kw["workdir"]) / _name(kw["prompt"])
                ).read_text(encoding="utf-8")
                return RunResult("j2", "DONE", 0, 1.0, False)

            with mock.patch(
                "packleader.agents.template.run_and_wait", side_effect=fake
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, err = _run_cli(_argv(paths, paths["doc"]))
            self.assertEqual(code, 0)
            self.assertEqual(seen["code_b"], 0)
            self.assertNotEqual(seen["a"], seen["b"])
            self.assertEqual(seen["after"], seen["before"])
            self.assertIn("Second document marker.", seen["b_text"])
            self.assertNotIn("Second document marker.", seen["before"])
            self.assertEqual(_left(tmp), [])

    def test_bl105_t3_agent_error_leaves_no_prompt_file(self):
        with temp_dir(prefix="pl-test-bl105-") as tmp:
            paths = _write_repo(tmp)
            seen = {}

            def fake(root, tpl, mode, **kw):
                seen["during"] = (
                    (Path(kw["workdir"]) / _name(kw["prompt"])).exists()
                )
                raise AgentError("boom")

            with mock.patch(
                "packleader.agents.template.run_and_wait", side_effect=fake
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, err = _run_cli(_argv(paths, paths["doc"]))
            self.assertEqual(code, 2)
            self.assertIn("boom", err)
            self.assertTrue(seen["during"])
            self.assertEqual(_left(tmp), [])

    def test_bl105_t4_agent_lookup_error_leaves_no_prompt_file(self):
        with temp_dir(prefix="pl-test-bl105-") as tmp:
            paths = _write_repo(tmp)
            with mock.patch(
                "packleader.agents.template.resolve",
                side_effect=AgentError("no agent"),
            ):
                code, out, err = _run_cli(_argv(paths, paths["doc"]))
            self.assertEqual(code, 2)
            self.assertIn("no agent", err)
            self.assertEqual(_left(tmp), [])


if __name__ == "__main__":
    unittest.main()
