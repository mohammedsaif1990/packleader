"""BL-179b: waived test files need no red evidence; `pl round` prechecks."""

import unittest
from pathlib import Path
from unittest import mock

from packleader import round_cmd as round_cmd_mod
from packleader import verify as verify_mod
from packleader.jobs import JobState
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_round_cmd import _fake_start_factory, _gates_config
from tests.test_verify import _add_test_file, _open_round, _run

WAIVED = """\
# brief

## Do

1. Do the thing in `tests/test_a.py`.
2. Follow the label in `tests/test_old.py`.
%s
## Tests

- T1 (Do 1): check the thing in `tests/test_a.py`. Red on base: fails without it.
"""

LINE = "No test: Do 2 because it only follows the label."

FILES = ["tests/test_a.py", "tests/test_old.py"]


def _changed_round(tmp, report="test_alpha passes\n"):
    """Open a round with a changed file, a new test and gates a and b."""
    ctx = _open_round(
        tmp, brief_text="# title\n\n- T1 do the thing\n",
        report_text=report,
    )
    (ctx["repo"] / "a.py").write_text(
        "x = 2\n", encoding="utf-8", newline="\n"
    )
    _add_test_file(ctx["repo"])
    _gates_config(ctx["root"], ("a", "b"))
    return ctx


def _round(ctx, *extra, taken=None):
    """Run `pl round --no-commit` with faked gates; return code/out/err/start."""
    fake = _fake_start_factory({"a": "j-a", "b": "j-b"})
    mapping = taken if taken is not None else {}
    with mock.patch.object(
        round_cmd_mod.gate, "start", side_effect=fake
    ) as gate_mock:
        with mock.patch.object(
            round_cmd_mod.gate, "take_up", return_value=mapping
        ):
            with mock.patch.object(
                round_cmd_mod.jobs, "watch", return_value=iter([])
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "state",
                    return_value=JobState("DONE", 0, ""),
                ):
                    code, out, err = _run(
                        ["round", ctx["batch"], "-m", "msg",
                         "--no-commit", "--root", ctx["root"],
                         *extra]
                    )
    return code, out, err, gate_mock


def _verify_step(ctx):
    data = state.load(ctx["batch"])
    rounds = data["members"]["app"]["rounds"]
    return rounds[-1]["steps"]["verify"]


class EvidenceFilesTest(unittest.TestCase):
    def test_bl179b_t1_a_waived_file_needs_no_evidence(self):
        fills = [
            LINE,
            "- " + LINE,
            "No test: Do 3, 4 and Do 2: a label.",
            "3. Do the other thing in `b.py`.\n\n"
            "No test: Do 2, `tests/test_old.py` is a label.",
        ]
        for fill in fills:
            with self.subTest(fill=fill):
                brief = WAIVED % fill
                self.assertEqual(
                    verify_mod._evidence_files(brief, FILES),
                    ["tests/test_a.py"],
                )

    def test_bl179b_t2_the_other_files_still_need_it(self):
        cases = [
            ("", FILES),
            ("No test: Do 12 because of docs.", FILES),
            ("No test: Do 3 because of 2 docs.", FILES),
        ]
        for fill, files in cases:
            with self.subTest(fill=fill):
                brief = WAIVED % fill
                self.assertEqual(
                    verify_mod._evidence_files(brief, files), files
                )
        with self.subTest(fill="extra bullet"):
            brief = WAIVED % LINE + (
                "- T2 (Do 2): follow the label in `tests/test_old.py`. "
                "Red on base: fails without it.\n"
            )
            self.assertEqual(
                verify_mod._evidence_files(brief, FILES), FILES
            )
        with self.subTest(fill="other files"):
            self.assertEqual(
                verify_mod._evidence_files(WAIVED % LINE, [
                    "tests/test_a.py", "tests/test_x.py",
                ]),
                ["tests/test_a.py", "tests/test_x.py"],
            )
        with self.subTest(fill="only waived"):
            self.assertEqual(
                verify_mod._evidence_files(
                    WAIVED % LINE, ["tests/test_old.py"]
                ),
                ["tests/test_old.py"],
            )
        with self.subTest(fill="no do section"):
            brief = (
                "# brief\n\n%s\n\n## Tests\n\n"
                "- T1 (Do 1): check `tests/test_a.py`. "
                "Red on base: fails without it.\n" % LINE
            )
            self.assertEqual(
                verify_mod._evidence_files(brief, FILES), FILES
            )

    def test_bl179b_t3_verify_takes_evidence_without_the_waived_file(self):
        with temp_dir(prefix="pl-test-bl179b-t3-") as tmp:
            ctx = _open_round(
                tmp, brief_text=WAIVED % LINE,
                report_text="test_alpha passes\n",
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            old = ctx["repo"] / "tests" / "test_old.py"
            old.write_text(
                "def test_label():\n    assert True\n",
                encoding="utf-8", newline="\n",
            )
            red = Path(tmp) / "red.txt"
            red.write_text(
                "FAILED tests/test_a.py::test_alpha\n",
                encoding="utf-8", newline="\n",
            )
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"],
                 "--red-evidence", str(red)]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (evidence ", out)


class EarlyVerifyTest(unittest.TestCase):
    def test_bl179b_t4_a_failing_check_stops_before_the_gates(self):
        with temp_dir(prefix="pl-test-bl179b-t4-") as tmp:
            ctx = _changed_round(tmp)
            red = Path(tmp) / "red.txt"
            red.write_text(
                "no test output here\n",
                encoding="utf-8", newline="\n",
            )
            code, out, err, gate_mock = _round(
                ctx, "--red-evidence", str(red)
            )
            self.assertEqual(code, 1, out + err)
            self.assertEqual(gate_mock.call_count, 0)
            self.assertIn("does not name test_a", out)
            self.assertIn("round: verify result in ", out)
            self.assertEqual(
                out.splitlines()[-1],
                "round: stopped at verify before the gates (rc 1)",
            )
            self.assertEqual(_verify_step(ctx)["outcome"], "fail")

    def test_bl179b_t5_a_clean_round_verifies_once_after_the_gates(self):
        with temp_dir(prefix="pl-test-bl179b-t5-") as tmp:
            ctx = _changed_round(tmp)
            with mock.patch.object(
                verify_mod, "_run_red", wraps=verify_mod._run_red
            ) as red_mock:
                code, out, err, gate_mock = _round(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertEqual(gate_mock.call_count, 1)
            self.assertEqual(red_mock.call_count, 1)
            self.assertEqual(out.count("verify: ok"), 1)
            self.assertLess(
                out.index("round: gates ok (2 gates)"),
                out.index("verify app r1"),
            )

    def test_bl179b_t6_no_early_check_when_every_gate_is_taken_up(self):
        with temp_dir(prefix="pl-test-bl179b-t6-") as tmp:
            ctx = _changed_round(tmp, report="test_ghost passes\n")
            data = state.load(ctx["batch"])
            state.set_step(
                data, "app", ctx["n"], "gates",
                jobs={"a": "j-a", "b": "j-b"},
            )
            state.save(ctx["batch"], data)
            state.write_tracker(ctx["batch"], data)
            code, out, err, gate_mock = _round(
                ctx, taken={"a": "j-a", "b": "j-b"}
            )
            self.assertEqual(code, 1, out + err)
            self.assertEqual(gate_mock.call_count, 0)
            self.assertIn("round: gates ok (2 gates)", out)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at verify (rc 1)"
            )


if __name__ == "__main__":
    unittest.main()
