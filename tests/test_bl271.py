"""BL-271, BL-273, BL-274: a number in quoted JSON, a full disk, and a commit of one's own in a round's worktree."""

import os
import sys
import unittest

from packleader import gate_report
from packleader.judge import cites
from tests.support import temp_dir
from tests.test_bl185 import _change, _round
from tests.test_verify import _git, _run, _write_config


class QuotedJsonTest(unittest.TestCase):
    def test_bl271_t1_a_number_in_quoted_json_is_no_cite(self):
        with temp_dir(prefix="pl-test-bl271-t1-") as tmp:
            with open(os.path.join(tmp, "a.py"), "w", encoding="utf-8") as handle:
                handle.write("x = 1\ny = 2\n")
            doc = "- T1 reads `a.py:%d` and sends `{\"since\":%d,'n':%d}`; see also `:%d` and `:%d`\n"
            doc = doc % (1, 1798639493000, 77, 2, 9)
            problems, _report = cites.scan(doc, [tmp])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(":9 has no file name", problems[0])


TEST = "def test_alpha():\n    pass\n\n\n%sassert 'x = 2' in open('a.py').read()\n"


class RoundTest(unittest.TestCase):
    def _open(self, tmp, gate, says=""):
        ctx = _round(tmp)
        path = os.path.join(tmp, "gate.py")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(gate)
        command = '\\"%s\\" \\"%s\\"' % (sys.executable.replace("\\", "/"), path.replace("\\", "/"))
        _write_config(
            ctx["root"], '[members.app.gates]\nunit = "%s"\n' % command, test_cmd='"%s" {tests}' % sys.executable
        )
        _change(ctx)
        with open(str(ctx["repo"] / "tests" / "test_a.py"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(TEST % says)
        return ctx

    def _go(self, ctx, *more):
        return _run(["round", ctx["batch"], "-m", "m", "--root", ctx["root"], *more])

    def test_bl273_t1_a_gate_on_a_full_disk_says_so(self):
        with temp_dir(prefix="pl-test-bl273-t1-") as tmp:
            ctx = self._open(tmp, "print('IOException: No space left on device')\nraise SystemExit(1)\n")
            code, out, err = self._go(ctx)
        self.assertEqual(code, 1, out + err)
        self.assertIn("HINT the output of gate unit says 'No space left on device'", out)

    def test_bl273_t2_the_words_of_each_system(self):
        for text in ("OSError: [Errno 28] No space left on device", "There is not enough space on the disk.",
                     "write failed: ENOSPC", "Disk quota exceeded"):
            self.assertTrue(gate_report.disk_full(text), text)
        self.assertEqual(gate_report.disk_full("StackOverflowError in DiskTest"), "")

    def test_bl273_t3_a_red_run_on_a_full_disk_is_flagged(self):
        with temp_dir(prefix="pl-test-bl273-t3-") as tmp:
            ctx = self._open(tmp, "print('fine')\n", says="print('ENOSPC')\n")
            code, out, err = self._go(ctx)
        self.assertEqual(code, 0, out + err)
        self.assertIn("FLAG the red run's output says 'ENOSPC'", out)
        with temp_dir(prefix="pl-test-bl273-t3b-") as tmp:
            ctx = self._open(tmp, "print('fine')\n", says="print('ENOSPC')\nraise SystemExit(3)\n")
            code, out, err = self._go(ctx)
        self.assertEqual(code, 1, out + err)
        self.assertIn("red-on-base not shown", out + err)
        self.assertIn("FLAG the red run's output says 'ENOSPC'", out)

    def test_bl274_t1_a_round_with_an_own_commit_stops_before_the_gates(self):
        with temp_dir(prefix="pl-test-bl274-t1-") as tmp:
            ctx = self._open(tmp, "print('the gate ran')\n")
            _git(ctx["repo"], "add", "a.py")
            _git(ctx["repo"], "commit", "-q", "-m", "my own file")
            own = _git(ctx["repo"], "rev-parse", "--short", "HEAD").strip()
            code, out, err = self._go(ctx)
            self.assertEqual(code, 2, out + err)
            self.assertIn("round: stopped at verify before the gates (rc 2)", out)
            self.assertIn("holds commits that pl commit did not make", err)
            self.assertIn("%s my own file; to take them back, run git reset --soft %s~1 there" % (own, own), err)
            code, out, err = self._go(ctx, "--no-commit")
            self.assertEqual(code, 0, out + err)
            _git(ctx["repo"], "reset", "-q", "--soft", own + "~1")
            code, out, err = self._go(ctx)
            self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
