"""A pass recorded with --red-evidence stands for the next verify of the same tree (BL-224)."""

import unittest

from tests.support import temp_dir
from tests.test_bl134b import _open_evidence_round, _verify_step, _write_evidence
from tests.test_verify import _run, _write_config

NAMED = "FAILED tests/test_a.py::test_alpha\n"
KEPT = "HINT red evidence kept from the round's last pl verify: "


def _recorded(tmp):
    """A round whose verify passed with an evidence file."""
    ctx = _open_evidence_round(tmp)
    _write_config(ctx["root"], test_cmd=None)
    path = _write_evidence(tmp, NAMED)
    _run(["verify", ctx["batch"], "--root", ctx["root"], "--red-evidence", path])
    return ctx, path


def _again(ctx):
    return _run(["verify", ctx["batch"], "--root", ctx["root"]])


class KeptEvidenceTest(unittest.TestCase):
    def test_bl224_t1_the_next_verify_keeps_the_accepted_file(self):
        with temp_dir(prefix="pl-test-bl224-t1-") as tmp:
            ctx, _ = _recorded(tmp)
            code, out, err = _again(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(KEPT, out)
            self.assertIn("red-on-base: ok (evidence ", out)
            self.assertTrue(_verify_step(ctx)["red_on_base"]["ok"])

    def test_bl224_t2_a_changed_worktree_or_file_is_not_trusted(self):
        with temp_dir(prefix="pl-test-bl224-t2-") as tmp:
            ctx, _ = _recorded(tmp)
            (ctx["repo"] / "a.py").write_text("x = 3\n", encoding="utf-8", newline="\n")
            code, out, err = _again(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertNotIn(KEPT, out)
        with temp_dir(prefix="pl-test-bl224-t2b-") as tmp:
            ctx, _ = _recorded(tmp)
            _write_evidence(tmp, NAMED + "edited\n")
            code, out, err = _again(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertNotIn(KEPT, out)

    def test_bl224_t3_no_red_takes_no_recorded_file(self):
        with temp_dir(prefix="pl-test-bl224-t3-") as tmp:
            ctx, _ = _recorded(tmp)
            code, out, err = _run(["verify", ctx["batch"], "--root", ctx["root"], "--no-red"])
            self.assertEqual(code, 1, out + err)
            self.assertNotIn(KEPT, out)

    def test_bl224_t4_pl_round_commits_with_the_recorded_file(self):
        with temp_dir(prefix="pl-test-bl224-t4-") as tmp:
            ctx, _ = _recorded(tmp)
            code, out, err = _run(["round", ctx["batch"], "--root", ctx["root"], "-m", "round one"])
            self.assertEqual(code, 0, out + err)
            self.assertIn(KEPT, out)


if __name__ == "__main__":
    unittest.main()
