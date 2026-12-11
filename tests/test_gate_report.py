"""Gate output short report, known failures and flaky retry (BL-52)."""

import unittest
from unittest import mock

from packleader import config
from packleader import gate_report
from packleader import round_cmd as round_cmd_mod
from packleader.jobs import JobState
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_config import _minimal_data
from tests.test_verify import _git, _open_round, _run, _write_config


_T1_TEXT = """\
FAIL: test_a (pkg.mod.C.test_a)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "pkg/mod.py", line 1, in test_a
    assert 1 == 2
AssertionError: 1 != 2
======================================================================
ERROR: test_b (pkg.mod.C.test_b)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "pkg/mod.py", line 2, in test_b
    {}["x"]
KeyError: 'x'
----------------------------------------------------------------------
Ran 2 tests
"""


class UnittestFailuresTest(unittest.TestCase):
    def test_bl52_t1_unittest_failures(self):
        self.assertEqual(
            gate_report.failures(_T1_TEXT),
            [
                ("pkg.mod.C.test_a", "AssertionError: 1 != 2"),
                ("pkg.mod.C.test_b", "KeyError: 'x'"),
            ],
        )


class PytestAndGradleTest(unittest.TestCase):
    def test_bl52_t2_pytest_and_gradle(self):
        text = (
            "FAILED tests/t.py::test_x - assert 0\n"
            "ERROR tests/t.py::test_y\n"
            "> Task :app:test FAILED\n"
            "FooTest > bar FAILED\n"
            "    java.lang.AssertionError: expected 1\n"
        )
        self.assertEqual(
            gate_report.failures(text),
            [
                ("tests/t.py::test_x", "assert 0"),
                ("tests/t.py::test_y", ""),
                (
                    "FooTest > bar",
                    "java.lang.AssertionError: expected 1",
                ),
            ],
        )


class ReasonCutAndDedupTest(unittest.TestCase):
    def test_bl52_t3_reason_cut_and_dedup(self):
        raw = "ab  " * 175
        line = "FAILED tests/t.py::test_dup - " + raw + "\n"
        found = gate_report.failures(line + line)
        expected = " ".join(raw.split())[:500]
        self.assertEqual(len(expected), 500)
        self.assertEqual(
            found, [("tests/t.py::test_dup", expected)]
        )
        self.assertNotIn("  ", found[0][1])


class KnownOnlyTest(unittest.TestCase):
    def test_bl52_t4_known_only(self):
        self.assertTrue(
            gate_report.known_only([("a.T.test_x", "")], ["test_x"])
        )
        self.assertFalse(
            gate_report.known_only(
                [("a.T.test_x", ""), ("a.T.test_z", "")], ["test_x"]
            )
        )
        self.assertFalse(gate_report.known_only([], ["x"]))
        self.assertFalse(gate_report.known_only([("a", "")], []))


class ConfigOkTest(unittest.TestCase):
    def test_bl52_t5_config_ok(self):
        data = _minimal_data()
        data["members"]["api"]["known_failures"] = ["t"]
        data["members"]["api"]["gate_retry"] = 2
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertFalse(
            any("known_failures" in item for item in warnings)
        )
        self.assertFalse(any("gate_retry" in item for item in warnings))


class ConfigErrorsTest(unittest.TestCase):
    def test_bl52_t6_config_errors(self):
        data = _minimal_data()
        data["members"]["api"]["known_failures"] = "t"
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.known_failures: expected list of strings",
            errors,
        )
        data = _minimal_data()
        data["members"]["api"]["known_failures"] = ["", "x"]
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.known_failures: expected list of strings",
            errors,
        )
        for bad in (4, -1, True, "1"):
            data = _minimal_data()
            data["members"]["api"]["gate_retry"] = bad
            errors, _warnings = config.validate(data)
            self.assertIn(
                "members.api.gate_retry: expected int 0-3", errors
            )


def _single_gate_config(root, member_fields=""):
    _write_config(
        root,
        verify_extra=member_fields + "[members.app.gates]\na = \"x\"\n",
    )


class RoundShortReportTest(unittest.TestCase):
    def test_bl52_t7_round_short_report(self):
        with temp_dir(prefix="pl-test-gate-report-t7-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _single_gate_config(ctx["root"])
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fake_calls = []

            def _fake_start(root, batch_dir, names, member=None,
                            round_n=None):
                fake_calls.append(list(names))
                data = state.load(str(batch_dir))
                state.set_step(
                    data, member, round_n, "gates", jobs={"a": "j-a"},
                )
                state.save(str(batch_dir), data)
                state.write_tracker(str(batch_dir), data)
                return 0

            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=_fake_start
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state",
                        return_value=JobState("DONE", 1, ""),
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output",
                            return_value=_T1_TEXT,
                        ):
                            code, out, err = _run(
                                ["round", ctx["batch"], "-m", "gates fail",
                                 "--root", ctx["root"]]
                            )
            self.assertEqual(code, 1, out + err)
            self.assertIn("round: gate a DONE rc 1", out)
            self.assertIn(
                "  x pkg.mod.C.test_a: AssertionError: 1 != 2", out
            )
            self.assertIn("  x pkg.mod.C.test_b: KeyError: 'x'", out)
            self.assertFalse(
                any(
                    line.startswith("  | ")
                    for line in out.splitlines()
                ),
                out,
            )
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at gates (rc 1)"
            )


class RoundKnownOnlyTest(unittest.TestCase):
    def test_bl52_t8_round_known_only_passes(self):
        with temp_dir(prefix="pl-test-gate-report-t8-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _single_gate_config(
                ctx["root"],
                'known_failures = ["test_a", "test_b"]\n',
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )

            def _fake_start(root, batch_dir, names, member=None,
                            round_n=None):
                data = state.load(str(batch_dir))
                state.set_step(
                    data, member, round_n, "gates", jobs={"a": "j-a"},
                )
                state.save(str(batch_dir), data)
                state.write_tracker(str(batch_dir), data)
                return 0

            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=_fake_start
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state",
                        return_value=JobState("DONE", 1, ""),
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output",
                            return_value=_T1_TEXT,
                        ):
                            with mock.patch.object(
                                round_cmd_mod.verify, "run",
                                return_value=0,
                            ) as verify_mock:
                                with mock.patch.object(
                                    round_cmd_mod.commit, "run",
                                    return_value=0,
                                ):
                                    code, out, err = _run(
                                        ["round", ctx["batch"], "-m", "msg",
                                         "--root", ctx["root"]]
                                    )
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "round: gate a known failures only (2)", out
            )
            self.assertIn("round: gates ok (1 gates)", out)
            self.assertEqual(verify_mock.call_count, 1)


def _counting_start_factory(calls, ids):
    def _start(root, batch_dir, names, member=None, round_n=None):
        job_id = ids[len(calls)]
        calls.append(list(names))
        data = state.load(str(batch_dir))
        state.set_step(
            data, member, round_n, "gates",
            jobs={name: job_id for name in names},
        )
        state.save(str(batch_dir), data)
        state.write_tracker(str(batch_dir), data)
        return 0

    return _start


class RoundFlakyRetryTest(unittest.TestCase):
    def test_bl52_t9_round_flaky_retry(self):
        with temp_dir(prefix="pl-test-gate-report-t9-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _single_gate_config(ctx["root"], "gate_retry = 1\n")
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            calls: list = []

            def _fake_state(root, job_id):
                if job_id == "j-a1":
                    return JobState("DONE", 1, "")
                if job_id == "j-a2":
                    return JobState("DONE", 0, "")
                raise AssertionError("unexpected job " + job_id)

            with mock.patch.object(
                round_cmd_mod.gate, "start",
                side_effect=_counting_start_factory(
                    calls, ["j-a1", "j-a2"]
                ),
            ) as start_mock:
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state",
                        side_effect=_fake_state,
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output", return_value=""
                        ):
                            with mock.patch.object(
                                round_cmd_mod.verify, "run",
                                return_value=0,
                            ):
                                with mock.patch.object(
                                    round_cmd_mod.commit, "run",
                                    return_value=0,
                                ):
                                    code, out, err = _run(
                                        ["round", ctx["batch"], "-m", "msg",
                                         "--root", ctx["root"]]
                                    )
            self.assertEqual(code, 0, out + err)
            self.assertEqual(start_mock.call_count, 2)
            self.assertEqual(calls, [["a"], ["a"]])
            self.assertEqual(calls[1], ["a"])
            self.assertIn(
                "round: gate a flaky: passed on retry 1", out
            )
            self.assertIn("round: gates ok (1 gates)", out)


class RoundRetryRepeatFailsTest(unittest.TestCase):
    def test_bl52_t10_round_retry_repeat_fails(self):
        with temp_dir(prefix="pl-test-gate-report-t10-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _single_gate_config(ctx["root"], "gate_retry = 1\n")
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            calls: list = []
            with mock.patch.object(
                round_cmd_mod.gate, "start",
                side_effect=_counting_start_factory(
                    calls, ["j-a1", "j-a2"]
                ),
            ) as start_mock:
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state",
                        return_value=JobState("DONE", 1, ""),
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output",
                            return_value="x\n",
                        ):
                            code, out, err = _run(
                                ["round", ctx["batch"], "-m", "gates fail",
                                 "--root", ctx["root"]]
                            )
            self.assertEqual(code, 1, out + err)
            self.assertEqual(start_mock.call_count, 2)
            self.assertEqual(out.count("round: gate a DONE rc 1"), 1)
            self.assertIn("  | x", out)


if __name__ == "__main__":
    unittest.main()
