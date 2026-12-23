"""BL-180a: `pl put` finds a bare brief name, `pl commit` ignores renamed gates, `--accept` records work done outside `pl implement`."""

import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import commit as commit_mod
from packleader import implement
from packleader.jobs import JobError, JobState
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_bl136a import _head, _repo, _set_base
from tests.test_bl136c import _write_report
from tests.test_commit import (
    _commit,
    _set_gate_jobs,
    _set_verify_ok,
    _write_config_gates,
)
from tests.test_implement import _fresh_put, _run_cli, _step
from tests.test_judge_run import needs_git
from tests.test_put import _put_setup
from tests.test_verify import _open_round


def _put(batch, brief, repo):
    return _run_cli(
        ["put", batch, brief, "--worktree", "feat-a", "--root", repo]
    )


def _fake_state(_root, job_id):
    if job_id == "j-old":
        return JobState("DONE", 1, "")
    if job_id == "j-gone":
        raise JobError("unknown job: j-gone")
    return JobState("DONE", 0, "")


def _ready(tmp, jobs_map):
    ctx = _open_round(tmp)
    _write_config_gates(ctx["root"])
    _set_verify_ok(ctx)
    _set_gate_jobs(ctx, jobs_map)
    (ctx["repo"] / "a.py").write_text(
        "x = 2\n", encoding="utf-8", newline="\n"
    )
    return ctx


@needs_git
class PutBareNameTest(unittest.TestCase):
    def test_t1_bare_name_found_in_batch_folder(self):
        with temp_dir(prefix="pl-test-bl180a-t1-") as tmp:
            repo, batch_dir, brief, _sha, wt = _put_setup(tmp)
            self.assertFalse((Path(batch_dir) / "state.json").exists())
            code, out, _ = _put(batch_dir, "brief_app_r1.md", repo)
            self.assertEqual(code, 0)
            self.assertIn("round 1 for app", out)
            data = state.load(batch_dir)
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["brief"], brief)
            self.assertEqual(
                (
                    Path(wt) / ".packleader" / "run" / "brief_app_r1.md"
                ).read_bytes(),
                Path(brief).read_bytes(),
            )

    def test_t2_missing_names_say_what_is_missing(self):
        with temp_dir(prefix="pl-test-bl180a-t2-") as tmp:
            repo, batch_dir, _brief, _sha, _wt = _put_setup(tmp)
            for name in ("nope.md", "sub/brief_app_r1.md"):
                code, _, err = _put(batch_dir, name, repo)
                self.assertEqual(code, 2)
                self.assertIn("error: %s not found" % name, err)
            missing = os.path.join(batch_dir, "no-such-batch")
            code, _, err = _put(missing, "brief_app_r1.md", repo)
            self.assertEqual(code, 2)
            self.assertIn(
                "batch folder %s not found; make the folder first"
                % missing,
                err,
            )
            self.assertFalse(Path(missing).exists())


class CommitRenamedGateTest(unittest.TestCase):
    def test_t3_old_gate_name_is_ignored_with_a_note(self):
        with temp_dir(prefix="pl-test-bl180a-t3-") as tmp:
            ctx = _ready(
                tmp,
                {
                    "assemble": "j-old",
                    "lint": "j-gone",
                    "unit": "j-unit",
                },
            )
            with mock.patch.object(
                commit_mod.jobs, "state", side_effect=_fake_state
            ):
                code, out, _ = _commit(ctx, "-m", "m")
            self.assertEqual(code, 0)
            self.assertIn(
                "NOTE gate assemble is no longer in the config of app; "
                "its result is ignored",
                out,
            )
            self.assertIn(
                "NOTE gate lint is no longer in the config of app; "
                "its result is ignored",
                out,
            )
            self.assertNotIn("NOTE gate unit", out)
            self.assertIn("commit: ok", out)

    def test_t4_configured_gate_still_counts(self):
        with temp_dir(prefix="pl-test-bl180a-t4a-") as tmp:
            ctx = _ready(tmp, {"assemble": "j-new", "unit": "j-old"})
            with mock.patch.object(
                commit_mod.jobs, "state", side_effect=_fake_state
            ):
                code, out, _ = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1)
            self.assertIn("REFUSED gate unit: DONE rc 1", out)
        with temp_dir(prefix="pl-test-bl180a-t4b-") as tmp:
            ctx = _ready(tmp, {"assemble": "j-new"})
            with mock.patch.object(
                commit_mod.jobs, "state", side_effect=_fake_state
            ):
                code, out, _ = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1)
            self.assertIn("REFUSED gate unit did not run", out)


@needs_git
class AcceptOutsideTest(unittest.TestCase):
    def test_t5_work_done_outside_is_recorded(self):
        with temp_dir(prefix="pl-test-bl180a-t5-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _write_report(wt, "done\n")
            with open(os.path.join(wt, "ok.py"), "wb") as handle:
                handle.write(b"x = 2\n")
            with mock.patch.object(
                implement.jobs, "start"
            ) as started:
                code, out, _ = _run_cli(
                    ["implement", batch, "--root", root, "--accept"]
                )
            self.assertEqual(code, 0)
            self.assertEqual(started.call_count, 0)
            self.assertIn(
                "accepted round 1 of app: the implement step is DONE "
                "(the work was done outside pl implement)",
                out,
            )
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "DONE")
            self.assertTrue(step["accepted"])
            self.assertEqual(
                step["detail"], "accepted: done outside pl implement"
            )

    def test_t6_outside_work_needs_report_and_files(self):
        with temp_dir(prefix="pl-test-bl180a-t6-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "no implementer report at "
                ".packleader/run/report_app_r1.md",
                err,
            )
            self.assertIn(
                "write the report there first, or run pl implement",
                err,
            )
            _write_report(wt, "done\n")
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "has no changed files besides the report", err
            )
            with open(os.path.join(wt, "bad.py"), "wb") as handle:
                handle.write(b"def f(:\n")
            code, _, err = _run_cli(
                ["implement", batch, "--root", root, "--accept"]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "1 changed Python file(s) do not compile", err
            )
            data = state.load(batch)
            for rnd in data["members"]["app"]["rounds"]:
                if rnd["n"] == 1:
                    self.assertNotIn("implement", rnd["steps"])


if __name__ == "__main__":
    unittest.main()
