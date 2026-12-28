"""BL-247, BL-248: a judge that gave no judgement says why, and two notes say no more and no less than they should."""

import unittest
from unittest import mock

from packleader.agents.template import RunResult
from packleader.judge import gate
from tests.support import temp_dir
from tests.test_judge_run import _run_cli, _write_repo, needs_git
from tests.test_verify import _add_test_file, _open_round, _verify, _write_config

ESCAPE = "\\" + "u2026"


class JudgeReplyTest(unittest.TestCase):
    def _unscorable(self, reply):
        with temp_dir(prefix="pl-test-bl247-") as tmp:
            paths = _write_repo(tmp)
            done = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch("packleader.agents.template.run_and_wait", return_value=done), \
                    mock.patch("packleader.jobs.output", return_value=reply):
                return _run_cli(["judge", "run", paths["doc"], "--source", paths["source"], "--root", tmp])

    @needs_git
    def test_bl247_t1_an_unscorable_reply_is_quoted(self):
        code, out, err = self._unscorable("starting\n\x1b[31mAPI Error: Unable to connect\x1b[0m\n\n")
        self.assertEqual(code, 1, out + err)
        self.assertIn("NOTE the judge agent's reply ends: API Error: Unable to connect\n", out)
        self.assertIn("(it is empty)", self._unscorable("\n")[1])


class NoteTest(unittest.TestCase):
    def test_bl247_t2_a_kept_line_of_a_diff_gives_no_note(self):
        kept = ["```diff", "@@ -1,2 +1,2 @@", " x = '%s'" % ESCAPE, "-old = '%s'" % ESCAPE, "+new = 1", "```"]
        self.assertEqual(gate.notes("\n".join(kept)), [])

    def test_bl247_t3_an_added_line_and_plain_code_still_give_one(self):
        added = ["```diff", "@@ -1,2 +1,2 @@", " x = 1", "+y = '%s'" % ESCAPE, "```", "", "```", " z = '%s'" % ESCAPE, "```"]
        self.assertIn("at line 4, 8: ", gate.notes("\n".join(added))[0])

    @needs_git
    def test_bl247_t4_a_missing_test_cmd_names_the_class_form(self):
        with temp_dir(prefix="pl-test-bl247-t4-") as tmp:
            ctx = _open_round(tmp, brief_text="# brief\n\n- T1 do the thing\n", report_text="Implemented; test_alpha passes.\n")
            _write_config(ctx["root"], test_cmd=None)
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
        self.assertEqual(code, 1, out + err)
        self.assertIn("test_cmd missing for member app", out)
        self.assertIn("{test_classes:--tests}", out)


if __name__ == "__main__":
    unittest.main()
