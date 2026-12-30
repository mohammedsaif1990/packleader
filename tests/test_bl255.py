"""BL-255, BL-257, BL-259: lost escapes are flagged, the judge knows a snapshot, evidence says its way out."""

import unittest
from unittest import mock

from packleader import verify_given
from packleader.agents.template import RunResult
from packleader.judge import history
from tests.support import temp_dir
from tests.test_bl134b import _open_evidence_round, _write_evidence
from tests.test_bl175b import _out, _tree
from tests.test_bl202 import _block
from tests.test_judge_run import PASS_RAW, _run_cli, needs_git
from tests.test_verify import _open_round, _run, _verify, _write_config

OPEN = "\\" + "u2066"
CLOSE = "\\" + "u206C"


class EscapeTest(unittest.TestCase):
    def test_bl255_t1_verify_names_the_escape_that_was_lost(self):
        brief = "# brief\n\n" + _block(["a = '%s'" % OPEN, "b = '%s'" % CLOSE])
        with temp_dir(prefix="pl-test-bl255-t1-") as tmp:
            ctx = _open_round(tmp, brief_text=brief, report_text="done\n")
            text = "a = '%s'\nb = '%s'\n" % (OPEN, chr(0x200E))
            (ctx["repo"] / "a.py").write_text(text, encoding="utf-8", newline="\n")
            code, out, err = _verify(ctx)
        self.assertEqual(code, 0, out + err)
        self.assertIn("FLAG brief line 5: no changed file holds the escape %s; " % CLOSE, out)
        self.assertNotIn("the escape %s" % OPEN, out)

    def test_bl255_t2_kept_escapes_and_plain_text_are_left_alone(self):
        brief = "say %s\n" % OPEN + _block(["b = '%s'" % CLOSE])
        self.assertEqual(verify_given.lost_escapes(brief, ["a"], lambda path: CLOSE.lower()), [])
        self.assertEqual(len(verify_given.lost_escapes(brief, ["a"], lambda path: None)), 1)


class SnapshotNoteTest(unittest.TestCase):
    @needs_git
    def test_bl255_t3_the_judge_is_told_what_head_is(self):
        with temp_dir(prefix="pl-test-bl255-t3-") as tmp:
            base, tree, paths = _tree(tmp)
            under = _out("rev-parse", "--short=12", "HEAD", cwd=tree)
            done = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch("packleader.agents.template.run_and_wait", return_value=done):
                with mock.patch("packleader.jobs.output", return_value=PASS_RAW):
                    code, out, err = _run_cli(
                        ["judge", "run", paths["doc"], "--source", paths["source"], "--root", base, "--worktree", tree]
                    )
            self.assertEqual(code, 0, out + err)
            prompt = history.history_file(base, paths["doc"]).parent / "prompt_t1.md"
            self.assertIn(
                "HEAD is a snapshot made for this review: commit %s plus the changes on disk that are not committed. "
                "A document that names %s as its base is right." % (under, under),
                prompt.read_text(encoding="utf-8"),
            )


class EvidenceTest(unittest.TestCase):
    def test_bl255_t4_the_stop_names_the_way_out(self):
        with temp_dir(prefix="pl-test-bl255-t4-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = _write_evidence(tmp, "FAILED tests/test_abc.py\n")
            code, out, err = _run(["verify", ctx["batch"], "--root", ctx["root"], "--red-evidence", path])
        self.assertEqual(code, 1, out + err)
        self.assertIn("HINT one evidence file may hold the output of several runs: ", out)
        self.assertIn("the brief needs a line: No test: Do N because ...", out)


if __name__ == "__main__":
    unittest.main()
