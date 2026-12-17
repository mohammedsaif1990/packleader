"""`pl round` prints where the verify result lives (BL-131a)."""

import os
import unittest

from tests.support import temp_dir
from tests.test_verify import _git, _open_round, _run


class RoundResultPathTest(unittest.TestCase):
    def test_bl131_t1_pass_prints_result_path(self):
        with temp_dir(prefix="pl-test-bl131-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _run(
                ["round", ctx["batch"], "--no-commit",
                 "--root", ctx["root"]]
            )
            expected = "round: verify result in %s" % os.path.join(
                ctx["batch"], "state.json"
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn(expected, out.splitlines())

    def test_bl131_t2_stop_prints_result_path(self):
        with temp_dir(prefix="pl-test-bl131-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text=None,
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _run(
                ["round", ctx["batch"], "-m", "verify fails",
                 "--root", ctx["root"]]
            )
            expected = "round: verify result in %s" % os.path.join(
                ctx["batch"], "state.json"
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn(expected, out.splitlines())
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at verify (rc 1)"
            )


if __name__ == "__main__":
    unittest.main()
