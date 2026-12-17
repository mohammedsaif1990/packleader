"""`pl round` names gate jobs still running when it stops (BL-139d)."""

import unittest
from unittest import mock

from packleader import round_cmd as round_cmd_mod
from packleader.jobs import JobState
from tests.support import temp_dir
from tests.test_round_cmd import _fake_start_factory, _gates_config
from tests.test_verify import _open_round, _run


class RoundStillRunningTest(unittest.TestCase):
    def test_bl139d_t1_names_running_gate(self):
        with temp_dir(prefix="pl-test-bl139d-t1-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fake = _fake_start_factory({"a": "j-a", "b": "j-b"})

            def _fake_state(root, job_id):
                if job_id == "j-a":
                    return JobState("DONE", 1, "")
                return JobState("RUNNING", None, "")

            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=fake
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state", side_effect=_fake_state
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output",
                            return_value="boom line\n",
                        ):
                            with mock.patch.object(
                                round_cmd_mod.verify, "run",
                                return_value=0,
                            ):
                                code, out, err = _run(
                                    ["round", ctx["batch"], "-m", "still runs",
                                     "--root", ctx["root"]]
                                )
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "round: gate b still running as job j-b; wait with: "
                "pl wait j-b, or stop it with: pl job stop j-b",
                out,
            )
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at gates (rc 1)"
            )
            self.assertNotIn("still running as job j-a", out)

    def test_bl139d_t2_no_running_gate(self):
        with temp_dir(prefix="pl-test-bl139d-t2-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fake = _fake_start_factory({"a": "j-a", "b": "j-b"})
            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=fake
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
                            return_value="boom line\n",
                        ):
                            with mock.patch.object(
                                round_cmd_mod.verify, "run",
                                return_value=0,
                            ):
                                code, out, err = _run(
                                    ["round", ctx["batch"], "-m", "none runs",
                                     "--root", ctx["root"]]
                                )
            self.assertEqual(code, 1, out + err)
            self.assertNotIn("still running", out)

    def test_bl139d_t3_start_rc_names_running_gate(self):
        with temp_dir(prefix="pl-test-bl139d-t3-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ("a", "b"))
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            fake = _fake_start_factory({"a": "j-a", "b": "j-b"})

            def _fake_start(root, batch_dir, names, member=None, round_n=None):
                fake(
                    root, batch_dir, names, member=member, round_n=round_n
                )
                return 2

            def _fake_state(root, job_id):
                if job_id == "j-b":
                    return JobState("RUNNING", None, "")
                return JobState("DONE", 1, "")

            with mock.patch.object(
                round_cmd_mod.gate, "start", side_effect=_fake_start
            ):
                with mock.patch.object(
                    round_cmd_mod.jobs, "watch", return_value=iter([])
                ):
                    with mock.patch.object(
                        round_cmd_mod.jobs, "state", side_effect=_fake_state
                    ):
                        with mock.patch.object(
                            round_cmd_mod.jobs, "output",
                            return_value="boom line\n",
                        ):
                            with mock.patch.object(
                                round_cmd_mod.verify, "run",
                                return_value=0,
                            ):
                                code, out, err = _run(
                                    ["round", ctx["batch"], "-m", "start fails",
                                     "--root", ctx["root"]]
                                )
            self.assertEqual(code, 2, out + err)
            self.assertIn("round: gate b still running as job j-b", out)
            self.assertEqual(
                out.splitlines()[-1], "round: stopped at gates (rc 2)"
            )


if __name__ == "__main__":
    unittest.main()
