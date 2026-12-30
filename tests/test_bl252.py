"""BL-252, BL-253: a host that gives no answer and a moved worktree are told before any test runs."""

import unittest

from packleader.jobs import JobError
from tests.support import temp_dir
from tests.test_bl185 import _change, _commit, _move_main, _round
from tests.test_commit import _set_verify_ok
from tests.test_remote_verify import _cap_run, _open_remote, _pairs, _patched_jobs, _patched_remote
from tests.test_verify import _git, _run, _write_config


def _move_off(ctx):
    """Put the worktree on another history: the round's base is not in it."""
    _move_main(ctx)
    _git(ctx["repo"], "checkout", "-q", "--orphan", "fresh")
    _git(ctx["repo"], "commit", "-q", "-m", "new root")
    head = _git(ctx["repo"], "rev-parse", "HEAD").strip()
    return 'pl rebase "%s" --member app --round 1 --onto %s' % (ctx["batch"], head[:12])


class HostSilentTest(unittest.TestCase):
    def _verify(self, tmp, name, reply):
        root, batch = _open_remote(tmp)
        pairs = [(sub, reply if sub == name else old) for sub, old in _pairs()]
        with _patched_remote(pairs), _patched_jobs():
            return _cap_run(root, batch, no_red=True)

    def test_bl252_t1_no_answer_is_not_a_missing_report(self):
        for name in ("report_app_r1", "brief_app_r1"):
            with temp_dir(prefix="pl-test-bl252-t1-") as tmp:
                code, out, err = self._verify(tmp, name, JobError("ssh: connect to host box: refused"))
            self.assertEqual(code, 2, out + err)
            self.assertIn(
                ".packleader/run/%s.md could not be read on host box: ssh: connect to host box: refused; "
                "run this again when the host answers" % name, err)
            self.assertNotIn("missing or empty", out)


class MovedOffTest(unittest.TestCase):
    def test_bl252_t2_round_stops_before_the_gates(self):
        with temp_dir(prefix="pl-test-bl252-t2-") as tmp:
            ctx = _round(tmp)
            _write_config(ctx["root"], '[members.app.gates]\nunit = "exit 0"\n')
            line = _move_off(ctx)
            _change(ctx)
            code, out, err = _run(["round", ctx["batch"], "-m", "m", "--root", ctx["root"]])
            self.assertEqual(code, 2, out + err)
            self.assertIn("was moved to a history without its base; run %s, then this again" % line, err)
            self.assertIn("round: stopped at verify before the gates (rc 2)", out)

    def test_bl252_t3_commit_names_the_line_and_it_works(self):
        with temp_dir(prefix="pl-test-bl252-t3-") as tmp:
            ctx = _round(tmp)
            _set_verify_ok(ctx)
            line = _move_off(ctx)
            code, out, err = _commit(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn("the worktree was moved to a history without its base: run %s, then pl round again" % line, out)
            code, out, err = _run(["rebase", ctx["batch"], "--onto", line.split()[-1], "--root", ctx["root"]])
            self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
