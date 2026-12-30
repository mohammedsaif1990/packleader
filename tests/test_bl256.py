"""BL-256, BL-258: how a run ended is told: a limit after the work, no changed file, a suspended machine."""

import unittest
from unittest import mock

from packleader.agents import template
from packleader.agents.template import RunResult
from tests.support import temp_dir
from tests.test_agents import _basic_tpl
from tests.test_bl239 import _Clock
from tests.test_judge_run import _run_cli, _write_repo, needs_git
from tests.test_verify import _open_round, _run, _write_config

SLEPT = "the machine was suspended for 40 min while it ran"


def _role_run(tmp, result, output, files):
    """Run the implementer role; each agent writes `files` in the worktree and ends with `result`."""
    ctx = _open_round(tmp, report_text="")
    _write_config(ctx["root"], '[roles.implementer]\nagent = "claude"\nfallback = ["codex"]\n')

    def agent(*_args, **_kw):
        for name, text in files.items():
            (ctx["repo"] / name).write_text(text, encoding="utf-8", newline="\n")
        return result

    with mock.patch.object(template, "run_and_wait", side_effect=agent) as ran:
        with mock.patch("packleader.jobs.output", return_value=output):
            code, out, err = _run(["_role-run", ctx["batch"], "app", "1", "--root", ctx["root"]])
    return code, out + err, ran.call_count


REPORT = ".packleader/run/report_app_r1.md"


class ImplementTest(unittest.TestCase):
    def test_bl256_t1_a_limit_after_the_report_is_done(self):
        for rc in (0, 1):
            with self.subTest(rc=rc), temp_dir(prefix="pl-test-bl256-t1-") as tmp:
                code, text, runs = _role_run(
                    tmp, RunResult("j1", "DONE", rc, 1.0, False), "usage limit reached",
                    {"a.py": "x = 2\n", REPORT: "all done\n"},
                )
                self.assertEqual((code, runs), (0, 1), text)
                self.assertIn("DONE done by claude; it hit its limit after it had finished", text)

    def test_bl256_t2_a_limit_before_the_report_goes_on(self):
        with temp_dir(prefix="pl-test-bl256-t2-") as tmp:
            code, text, runs = _role_run(
                tmp, RunResult("j1", "DONE", 1, 1.0, False), "usage limit reached", {"a.py": "x = 2\n"},
            )
            self.assertEqual((code, runs), (1, 2), text)
            self.assertIn("codex hit a limit and no fallback is left", text)

    def test_bl256_t3_a_run_that_changed_nothing_failed(self):
        with temp_dir(prefix="pl-test-bl256-t3-") as tmp:
            code, text, _runs = _role_run(
                tmp, RunResult("j1", "DONE", 0, 1.0, False, slept_s=2400.0), "bye", {REPORT: "I could not start\n"},
            )
            self.assertEqual(code, 1, text)
            self.assertIn("FAILED the run ended without a changed file (done by claude; %s)" % SLEPT, text)
            self.assertIn("its report may say why: %s" % REPORT, text)
            self.assertIn("run the same round again with: pl implement", text)


class SuspendedTest(unittest.TestCase):
    def test_bl256_t4_the_run_says_how_long(self):
        clock = _Clock()
        states = [template.jobs.JobState("RUNNING", None, ""), template.jobs.JobState("DONE", 0, "")]
        with mock.patch.object(template, "run_agent", return_value="j1"):
            with mock.patch.object(template.jobs, "state", side_effect=states):
                res = template.run_and_wait(
                    "root", _basic_tpl(), "rw", workdir="/w", prompt="go", timeout_s=600,
                    clock=clock, sleep=lambda s: clock.sleep(s + 2400),
                )
        self.assertEqual((res.state, res.slept_s, res.elapsed_s), ("DONE", 2400.0, 1.0))
        self.assertEqual(template.slept_note(res), SLEPT)
        self.assertEqual(template.slept_note(RunResult("j1", "DONE", 0, 1.0, False)), "")

    @needs_git
    def test_bl256_t5_the_judge_names_it(self):
        lost = template.jobs.JobError("no output")
        for state, output in (("DONE", ["half an answer"]), ("DIED", [""]), ("DONE", lost)):
            with self.subTest(state=state, output=output), temp_dir(prefix="pl-test-bl256-t5-") as tmp:
                paths = _write_repo(tmp)
                result = RunResult("j1", state, 0, 1.0, False, slept_s=2400.0)
                with mock.patch.object(template, "run_and_wait", return_value=result):
                    with mock.patch("packleader.jobs.output", side_effect=output):
                        code, out, _err = _run_cli(
                            ["judge", "run", paths["doc"], "--source", paths["source"], "--root", tmp]
                        )
                self.assertEqual(code, 1, out)
                self.assertIn("NOTE %s, which may have cut it off" % SLEPT, out)


if __name__ == "__main__":
    unittest.main()
