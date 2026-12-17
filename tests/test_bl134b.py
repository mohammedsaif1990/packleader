"""BL-134b: `pl verify --red-evidence FILE` for tests run outside `test_cmd`."""

import hashlib
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_verify import (
    _add_test_file,
    _git,
    _open_round,
    _run,
    _write_config,
)

BRIEF = "# brief\n\n- T1 do the thing\n"


def _open_evidence_round(tmp):
    """Open a round with a test bullet, a report and a new test file."""
    ctx = _open_round(tmp, brief_text=BRIEF, report_text="done\n")
    (ctx["repo"] / "a.py").write_text(
        "x = 2\n", encoding="utf-8", newline="\n"
    )
    _add_test_file(ctx["repo"])
    return ctx


def _write_evidence(tmp, text):
    """Write the evidence file outside the repo; return its path string."""
    path = str(Path(tmp) / "red.txt")
    Path(path).write_text(text, encoding="utf-8", newline="\n")
    return path


def _verify_step(ctx):
    data = state.load(ctx["batch"])
    rounds = data["members"]["app"]["rounds"]
    return rounds[-1]["steps"]["verify"]


class RedEvidenceTest(unittest.TestCase):
    def test_bl134b_t1_evidence_ok(self):
        with temp_dir(prefix="pl-test-bl134b-t1-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = _write_evidence(tmp, "FAILED tests/test_a.py::test_alpha\n")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", path]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (evidence ", out)
            self.assertIn("not run by pl", out)
            step = _verify_step(ctx)
            red = step["red_on_base"]
            self.assertEqual(red["evidence"], os.path.abspath(path))
            self.assertTrue(red["ok"])
            self.assertEqual(
                red["sha256"],
                hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            )

    def test_bl134b_t2_evidence_missing_name(self):
        with temp_dir(prefix="pl-test-bl134b-t2-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = _write_evidence(tmp, "FAILED tests/test_abc.py\n")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", path]
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL red evidence ", out)
            self.assertIn("does not name test_a", out)

    def test_bl134b_t3_evidence_unreadable(self):
        with temp_dir(prefix="pl-test-bl134b-t3-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = str(Path(tmp) / "red.txt")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", path]
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("cannot read", out)

    def test_bl134b_t4_evidence_empty(self):
        with temp_dir(prefix="pl-test-bl134b-t4-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = _write_evidence(tmp, "\n")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", path]
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn(": empty", out)

    def test_bl134b_t5_evidence_wins_over_test_cmd(self):
        with temp_dir(prefix="pl-test-bl134b-t5-") as tmp:
            ctx = _open_evidence_round(tmp)
            path = _write_evidence(tmp, "FAILED tests/test_a.py::test_alpha\n")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", path]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("not run by pl", out)
            self.assertNotIn("red-on-base: ok (rc", out)

    def test_bl134b_t6_evidence_and_no_red_conflict(self):
        with temp_dir(prefix="pl-test-bl134b-t6-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = _write_evidence(tmp, "FAILED tests/test_a.py::test_alpha\n")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--no-red", "--red-evidence", path]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn(
                "--red-evidence and --no-red cannot be used together", err
            )
            code, out, err = _run(
                ["round", ctx["batch"], "--root", ctx["root"],
                 "--no-red", "--red-evidence", path, "--no-commit"]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn(
                "--red-evidence and --no-red cannot be used together", err
            )

    def test_bl134b_t7_no_red_refusal_names_evidence(self):
        with temp_dir(prefix="pl-test-bl134b-t7-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"], "--no-red"]
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "pass --red-evidence FILE when the tests run outside test_cmd",
                out,
            )

    def test_bl134b_t8_round_passes_evidence(self):
        with temp_dir(prefix="pl-test-bl134b-t8-") as tmp:
            ctx = _open_evidence_round(tmp)
            path = _write_evidence(tmp, "FAILED tests/test_a.py::test_alpha\n")
            with mock.patch(
                "packleader.round_cmd.run", return_value=0
            ) as fake:
                code, out, err = _run(
                    ["round", ctx["batch"], "--root", ctx["root"],
                     "-m", "x", "--red-evidence", path]
                )
            self.assertEqual(code, 0, out + err)
            self.assertEqual(fake.call_args.kwargs["red_evidence"], path)

    def test_bl134b_t9_evidence_round_commits(self):
        with temp_dir(prefix="pl-test-bl134b-t9-") as tmp:
            ctx = _open_evidence_round(tmp)
            _write_config(ctx["root"], test_cmd=None)
            path = _write_evidence(tmp, "FAILED tests/test_a.py::test_alpha\n")
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", path]
            )
            self.assertEqual(code, 0, out + err)
            code, out, err = _run(
                ["commit", ctx["batch"], "--root", ctx["root"],
                 "-m", "evidence round"]
            )
            self.assertEqual(code, 0, out + err)
            self.assertEqual(
                _git(ctx["repo"], "log", "-1", "--format=%s").strip(),
                "evidence round",
            )


if __name__ == "__main__":
    unittest.main()
