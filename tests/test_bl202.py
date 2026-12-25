"""Notes beside a passed gate, the no-shell note and `pl rebase --onto` (BL-202, BL-203)."""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents import canary
from packleader.judge import gate
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_bl140b import _clean_doc, _setup
from tests.test_commit import _head
from tests.test_implement import _add_round, _new_batch, _run_cli, _write_pack
from tests.test_verify import _git, _open_round, _run

ESCAPE = "\\" + "u0661"
FENCE = "`" * 3


def _block(lines):
    return "%s\n%s\n%s\n" % (FENCE, "\n".join(lines), FENCE)


class GateNoteTest(unittest.TestCase):
    def test_bl202_t1_escapes_in_code_give_a_note_and_the_gate_passes(self):
        with temp_dir(prefix="pl-test-bl202-t1-") as tmp:
            _main, wt = _setup(tmp)
            head = _clean_doc()
            doc = wt / "brief.md"
            doc.write_text(head + _block(["a", "x = '%s'" % ESCAPE]), encoding="utf-8")
            code, out, err = _run_cli(["judge", "gate", str(doc), "--root", str(wt)])
            self.assertEqual(code, 0, out + err)
            note = "note: Unicode escapes in code at line %d: "
            self.assertIn(note % (len(head.splitlines()) + 3), out)
            self.assertEqual(out.splitlines()[-1], "GATE: ok")

    def test_bl202_t2_only_code_counts_and_a_long_list_is_cut(self):
        self.assertEqual(gate.notes("say %s\n" % ESCAPE + _block(["users", "C:" + "\\" + "users"])), [])
        found = gate.notes(_block([ESCAPE] * 7))
        self.assertEqual(len(found), 1)
        self.assertIn("at line 2, 3, 4, 5, 6 and 2 more: ", found[0])


class ShellNoteTest(unittest.TestCase):
    def _start(self, tmp, shell):
        cache = Path(tmp) / "canary"
        cache.mkdir()
        if shell is not None:
            saved = {"checks": {"7": shell}, "at": "2026-01-02T03:04:05+00:00"}
            name = "%s-a.json" % canary.host_name()
            (cache / name).write_text(json.dumps(saved), encoding="utf-8")
        _write_pack(tmp)
        batch = _new_batch(tmp)
        _add_round(batch)
        with mock.patch.dict(os.environ, {"PACKLEADER_CANARY_DIR": str(cache)}):
            with mock.patch("packleader.jobs.start", return_value="j1"):
                code, out, err = _run_cli(["implement", batch, "--root", tmp])
        self.assertEqual(code, 0, out + err)
        return out

    def test_bl202_t3_implement_says_that_the_agent_has_no_shell(self):
        for shell, told in (("fail", True), ("pass", False), (None, False)):
            with self.subTest(shell=shell), temp_dir(prefix="pl-test-bl202-t3-") as tmp:
                out = self._start(tmp, shell)
                note = "note: a could not run a shell command here (pl agent canary, 2026-01-02)"
                self.assertEqual(note in out, told, out)


class RebaseOntoTest(unittest.TestCase):
    def test_bl203_t4_onto_names_a_base_outside_the_old_history(self):
        with temp_dir(prefix="pl-test-bl203-t4-") as tmp:
            ctx = _open_round(tmp)
            repo = ctx["repo"]
            old = _head(repo)
            _git(repo, "checkout", "--orphan", "other")
            _git(repo, "commit", "-m", "other")
            new = _head(repo)
            argv = ["rebase", ctx["batch"], "--root", ctx["root"]]
            code, out, err = _run(argv)
            self.assertEqual(code, 2, out + err)
            self.assertIn("--member app --round 1 --onto %s" % new[:12], err)
            code, out, err = _run(argv + ["--onto", old])
            self.assertEqual(code, 2, out + err)
            self.assertIn("HEAD is %s, not %s" % (new[:12], old[:12]), err)
            for name in ("nowhere", "--all"):
                code, out, err = _run(argv + ["--onto=" + name])
                self.assertEqual(code, 2, out + err)
                self.assertIn("--onto %s is not a commit there" % name, err)
            rnd = state.load(ctx["batch"])["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["base_sha"], old)
            code, out, err = _run(argv + ["--onto", "other"])
            self.assertEqual(code, 0, out + err)
            rnd = state.load(ctx["batch"])["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["base_sha"], new)
            self.assertEqual(rnd["steps"]["rebase"]["from_sha"], old)


if __name__ == "__main__":
    unittest.main()
