"""BL-100: judge explains COMPUTED and names its job at the start."""

import json
import os
import unittest
from unittest import mock

from packleader.agents import template
from packleader.agents.template import RunResult
from packleader.judge import score
from tests.support import temp_dir
from tests.test_agents import _basic_tpl
from tests.test_judge_core import _run, _write
from tests.test_judge_run import PASS_RAW, _run_cli, _write_repo

EXPECTED_NOTE = (
    "COMPUTED differs from the model score: it is 10 minus the costs "
    "in brackets above (a cosmetic finding costs 0; a blocking A or G "
    "finding caps it at 5 or 4), and RESULT uses COMPUTED with pass mark 8"
)


class Bl100T1ExplainTest(unittest.TestCase):
    def test_bl100_t1_explain(self):
        self.assertEqual(score.explain(9, 10), EXPECTED_NOTE)
        self.assertEqual(score.explain(4, 6), EXPECTED_NOTE)
        self.assertIsNone(score.explain(10, 10))
        self.assertIsNone(score.explain(8, 8))
        self.assertIsNotNone(score.explain("9", 9))


class Bl100T2ScorePrintsNoteTest(unittest.TestCase):
    def test_bl100_t2_score_prints_note(self):
        with temp_dir(prefix="pl-test-bl100-t2-") as tmp:
            path = os.path.join(tmp, "raw.md")
            _write(
                path,
                json.dumps({"score": 9, "reason": "fine", "defects": []})
                + "\n",
            )
            code, out, _ = _run(["judge", "score", path])
            self.assertEqual(code, 0)
            self.assertEqual(
                out.splitlines()[-3:],
                ["COMPUTED 10", "NOTE " + EXPECTED_NOTE, "RESULT: ok 10"],
            )
            path2 = os.path.join(tmp, "raw2.md")
            _write(
                path2,
                json.dumps({"score": 10, "reason": "fine", "defects": []})
                + "\n",
            )
            code, out, _ = _run(["judge", "score", path2])
            self.assertEqual(code, 0)
            self.assertNotIn("NOTE", out)


class Bl100T3OnStartTest(unittest.TestCase):
    def test_bl100_t3_on_start(self):
        events = []

        def _state(root, job_id):
            events.append("state")
            return template.jobs.JobState("DONE", 0, "")

        tpl = _basic_tpl()
        with mock.patch.object(
            template, "run_agent", return_value="j7"
        ), mock.patch.object(template.jobs, "state", side_effect=_state):
            result = template.run_and_wait(
                "root",
                tpl,
                "ro",
                workdir="/w",
                prompt="go",
                timeout_s=10,
                on_start=lambda job_id: events.append("start:" + job_id),
            )
        self.assertEqual(result.job_id, "j7")
        self.assertEqual(result.state, "DONE")
        self.assertEqual(events, ["start:j7", "state"])
        with mock.patch.object(
            template, "run_agent", return_value="j7"
        ), mock.patch.object(template.jobs, "state", side_effect=_state):
            template.run_and_wait(
                "root", tpl, "ro", workdir="/w", prompt="go", timeout_s=10
            )
        self.assertEqual(events, ["start:j7", "state", "state"])
        self.assertFalse(
            [entry for entry in events[2:] if entry.startswith("start:")]
        )


class Bl100T4JudgePrintsJobAtStartTest(unittest.TestCase):
    def test_bl100_t4_judge_prints_job_at_start(self):
        with temp_dir(prefix="pl-test-bl100-t4-") as tmp:
            paths = _write_repo(tmp)

            def fake(root, tpl, form, **kw):
                kw["on_start"]("j9")
                return RunResult("j9", "DONE", 0, 1.0, False)

            with mock.patch(
                "packleader.agents.template.run_and_wait", side_effect=fake
            ), mock.patch("packleader.jobs.output", return_value=PASS_RAW):
                code, out, _ = _run_cli(
                    [
                        "judge",
                        "run",
                        paths["doc"],
                        "--source",
                        paths["source"],
                        "--root",
                        tmp,
                    ]
                )
            self.assertEqual(code, 0)
            lines = out.splitlines()
            self.assertIn("judge try 1 of at least 3: job j9 started", lines)
            self.assertIn("judge try 1 of at least 3: job j9", lines)
            self.assertLess(
                lines.index("judge try 1 of at least 3: job j9 started"),
                lines.index("judge try 1 of at least 3: job j9"),
            )
            self.assertEqual(
                lines[-3:],
                ["COMPUTED 10", "NOTE " + EXPECTED_NOTE, "RESULT: ok 10"],
            )


if __name__ == "__main__":
    unittest.main()
