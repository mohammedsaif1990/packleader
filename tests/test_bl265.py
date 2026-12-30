"""BL-265, BL-266, BL-267: a DONE round can be finished, a file that should be gone is named, three messages."""

import json
import os
import unittest
from unittest import mock

from packleader import implement
from packleader.judge import score
from tests.support import temp_dir
from tests.test_bl106 import _set, _steps
from tests.test_bl136a import DONE_RES, _head, _repo, _set_base, _write_bytes
from tests.test_commit import _commit, _set_verify_ok, _write_config_gates
from tests.test_implement import _fresh_put, _run_cli
from tests.test_judge_run import needs_git
from tests.test_verify import _open_round, _verify, _write_config


def _again(batch, root, *more):
    with mock.patch.object(implement.jobs, "start", return_value="j-9") as started:
        return _run_cli(["implement", batch, "--root", root, *more]) + (started.call_count,)


class AgainTest(unittest.TestCase):
    def test_bl265_t1_a_done_step_runs_again_only_when_asked(self):
        with temp_dir(prefix="pl-test-bl265-t1-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="DONE", detail="muse done")
            _set(batch, "verify", outcome="ok")
            code, _out, err, started = _again(batch, root)
            self.assertEqual((code, started), (2, 0))
            self.assertIn("was already implemented; put the brief again for a new round, or let the implementer", err)
            self.assertIn("pl implement %s --member app --round 1 --again" % batch, err)
            code, out, err, started = _again(batch, root, "--again")
            self.assertEqual((code, started), (0, 1), out + err)
            self.assertIn("the earlier try (job j-1) ended DONE: muse done", out)
            steps = _steps(batch)
            self.assertNotIn("verify", steps)
            self.assertEqual(steps["implement"]["outcome"], "RUNNING")
            self.assertEqual([item["job"] for item in steps["implement"]["earlier_tries"]], ["j-1"])

    def test_bl265_t2_a_committed_or_running_round_is_still_refused(self):
        for name, fields in (("commit", {"sha": "abc"}), ("implement", {"job": "j-1", "outcome": "RUNNING"})):
            with temp_dir(prefix="pl-test-bl265-t2-") as tmp:
                root, batch = _fresh_put(tmp)
                _set(batch, "implement", job="j-1", outcome="DONE", detail="muse done")
                _set(batch, name, **fields)
                code, _out, err, started = _again(batch, root, "--again")
                self.assertEqual((code, started), (2, 0), name)
                self.assertNotIn("--again", err)

    @needs_git
    def test_bl265_t3_the_implementer_is_told_of_the_earlier_run(self):
        with temp_dir(prefix="pl-test-bl265-t3-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _write_bytes(os.path.join(wt, "ok.py"), "x = 2\n")
            for tries, told in (([], False), ([{"job": "j-1", "outcome": "DONE"}], True)):
                _set(batch, "implement", job="j-2", outcome="RUNNING", earlier_tries=tries)
                with mock.patch.object(implement.fallback, "run_role", return_value=DONE_RES) as run:
                    _run_cli(["_role-run", batch, "app", "1", "--root", root])
                self.assertEqual("An earlier run already did part" in run.call_args.kwargs["prompt"], told)


class LeftFileTest(unittest.TestCase):
    def _round(self, brief, text, scope="flag"):
        with temp_dir(prefix="pl-test-bl266-") as tmp:
            ctx = _open_round(tmp, brief_text=brief, report_text="done\n")
            _write_config(ctx["root"], '[verify]\nscope = "%s"\n' % scope)
            path = ctx["repo"] / "a.py"
            if text is None:
                path.unlink()
            else:
                path.write_text(text, encoding="utf-8", newline="\n")
            (ctx["repo"] / "b.py").write_text("y = 1\n", encoding="utf-8", newline="\n")
            return _verify(ctx)

    def test_bl266_t1_a_file_the_brief_deletes_must_be_gone(self):
        diff = "# brief\n\n```diff\n--- a/a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x = 1\n```\n"
        for scope in ("flag", "off"):
            code, out, err = self._round(diff, "", scope)
            self.assertEqual(code, 1, out + err)
            self.assertIn("a.py: the brief deletes this file, but it is still there, empty; delete it in the worktree", out)
            self.assertNotIn("left empty", out)
        code, out, err = self._round(diff, None)
        self.assertEqual(code, 0, out + err)

    def test_bl266_t2_a_file_left_empty_is_named(self):
        code, out, err = self._round("# brief\n", "")
        self.assertEqual(code, 0, out + err)
        self.assertIn("FLAG a.py: left empty, though it had content before; delete it if the brief removes it", out)


class MessageTest(unittest.TestCase):
    def test_bl267_t1_the_refusal_names_the_gate_command(self):
        with temp_dir(prefix="pl-test-bl267-t1-") as tmp:
            ctx = _open_round(tmp)
            _write_config_gates(ctx["root"])
            _set_verify_ok(ctx)
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _commit(ctx, "-m", "gate missing")
        self.assertEqual(code, 1, out + err)
        self.assertIn("REFUSED gate unit did not run; run it alone with: pl gate %s unit --member " % ctx["batch"], out)

    def test_bl267_t2_the_judge_message_names_what_is_missing(self):
        with self.assertRaisesRegex(score.ScoreError, "^the answer has no reason and no defects$"):
            score.parse(json.dumps({"score": 8}))


if __name__ == "__main__":
    unittest.main()
