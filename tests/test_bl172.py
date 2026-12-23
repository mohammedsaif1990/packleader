"""BL-172: gates_serial runs a member's gates one after the other."""

import contextlib
import unittest
from unittest import mock

from packleader import config
from packleader import gate as gate_mod
from packleader import jobs
from packleader.jobs import JobError, JobState
from tests.support import temp_dir
from tests.test_bl166b import _write_job
from tests.test_config import _minimal_data
from tests.test_verify import _open_round, _run, _write_config


class _Jobs:
    """Fake jobs.start/watch/state; the log holds +x/-x gate tokens."""

    def __init__(self, **codes):
        self.codes = {k: list(v) for k, v in codes.items()}
        self.states = {}
        self.log = []
        self.n = 0

    def _gate(self, job_id):
        if "gate-" in job_id:
            return job_id.rsplit("gate-", 1)[-1]
        return job_id[-1:]

    def start(self, root, argv, cwd=None, tag="job", **_kwargs):
        self.n += 1
        job_id = "j%d-%s" % (self.n, tag)
        _write_job(root, job_id, list(argv), str(cwd))
        self.states[job_id] = JobState("RUNNING", None, "")
        self.log.append("+" + tag[-1:])
        return job_id

    def watch(self, root, job_id, **_kwargs):
        current = self.states.get(job_id)
        if current is not None and current.name == "RUNNING":
            gate = self._gate(job_id)
            pending = self.codes.get(gate)
            if pending:
                code = pending.pop(0)
            else:
                code = 0
            self.states[job_id] = JobState("DONE", code, "")
            self.log.append("-" + gate[-1:])
        return iter([])

    def state(self, root, job_id):
        try:
            return self.states[job_id]
        except KeyError:
            raise JobError("unknown job: %s" % job_id)

    @contextlib.contextmanager
    def patched(self):
        with mock.patch(
            "packleader.jobs.start", side_effect=self.start
        ), mock.patch(
            "packleader.jobs.watch", side_effect=self.watch
        ), mock.patch(
            "packleader.jobs.state", side_effect=self.state
        ):
            yield self


def _round(tmp, extra="gates_serial = true\n"):
    ctx = _open_round(tmp, brief_text="brief\n", report_text="done\n")
    verify_extra = (
        extra + "[members.app.gates]\nz = \"x\"\na = \"x\"\nm = \"x\"\n"
    )
    _write_config(ctx["root"], verify_extra=verify_extra)
    (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
    return ctx


class GatesSerialTest(unittest.TestCase):
    def test_bl172_t1_config(self):
        for value in (True, False):
            data = _minimal_data()
            data["members"]["api"]["gates_serial"] = value
            errors, warnings = config.validate(data)
            self.assertEqual(
                [e for e in errors if e.startswith(
                    "members.api.gates_serial: expected bool")],
                [],
            )
            self.assertEqual(
                [w for w in warnings if "gates_serial" in w], [],
            )
        for value in ("yes", 1):
            data = _minimal_data()
            data["members"]["api"]["gates_serial"] = value
            errors, warnings = config.validate(data)
            self.assertEqual(
                len([e for e in errors if e.startswith(
                    "members.api.gates_serial: expected bool")]),
                1,
            )
            self.assertEqual(
                [w for w in warnings if "gates_serial" in w], [],
            )

    def test_bl172_t2_one_after_the_other_in_file_order(self):
        with temp_dir(prefix="pl-test-bl172-t2a-") as tmp:
            ctx = _round(tmp)
            fake = _Jobs()
            with fake.patched():
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "serial ok",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 0, out + err)
            self.assertEqual(" ".join(fake.log), "+z -z +a -a +m -m")
            self.assertIn("round: gates ok (3 gates)", out)
        with temp_dir(prefix="pl-test-bl172-t2b-") as tmp:
            ctx = _round(tmp, extra="")
            fake = _Jobs()
            with fake.patched():
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "parallel ok",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 0, out + err)
            self.assertEqual(" ".join(fake.log), "+a +m +z -a -m -z")

    def test_bl172_t3_stops_at_the_first_failure_and_goes_on_from_there(self):
        with temp_dir(prefix="pl-test-bl172-t3-") as tmp:
            ctx = _round(
                tmp, extra="gates_serial = true\ngate_retry = 1\n",
            )
            fake = _Jobs(a=[1, 1])
            with fake.patched():
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "serial retry",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 1, out + err)
            self.assertEqual(" ".join(fake.log), "+z -z +a -a +a -a")
            self.assertIn("round: gate a DONE rc 1", out)
            self.assertEqual(out.splitlines()[-2:], [
                "round: gates not run: m",
                "round: stopped at gates (rc 1)",
            ])
            kept = len(fake.log)
            with fake.patched():
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "serial retry",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "round: gate z taken up from the last run", out,
            )
            self.assertEqual(" ".join(fake.log[kept:]), "+a -a +m -m")

    def test_bl172_t4_pl_gate_starts_one_at_a_time(self):
        with temp_dir(prefix="pl-test-bl172-t4-") as tmp:
            ctx = _round(tmp)
            fake = _Jobs()
            with fake.patched():
                code, out, err = _run(
                    ["gate", ctx["batch"], "z", "a",
                     "--root", ctx["root"]]
                )
                self.assertEqual(code, 2, out + err)
                self.assertIn("name one gate at a time", err)
                self.assertEqual(fake.log, [])
                code, out, err = _run(
                    ["gate", ctx["batch"], "z", "--root", ctx["root"]]
                )
                self.assertEqual(code, 0, out + err)
                code, out, err = _run(
                    ["gate", ctx["batch"], "a", "--root", ctx["root"]]
                )
                self.assertEqual(code, 2, out + err)
                self.assertIn(
                    "gate z still runs; wait with: pl wait j1-gate-z",
                    err,
                )
                with mock.patch(
                    "packleader.jobs.state",
                    side_effect=JobError("ssh box: down"),
                ), mock.patch(
                    "packleader.jobs.on_host", return_value=True,
                ):
                    code, out, err = _run(
                        ["gate", ctx["batch"], "a",
                         "--root", ctx["root"]]
                    )
                self.assertEqual(code, 2, out + err)
                self.assertIn(
                    "cannot tell whether gate z still runs: "
                    "job j1-gate-z: ssh box: down",
                    err,
                )
                list(jobs.watch(ctx["root"], "j1-gate-z"))
                code, out, err = _run(
                    ["gate", ctx["batch"], "a", "--root", ctx["root"]]
                )
                self.assertEqual(code, 0, out + err)
            self.assertEqual(" ".join(fake.log), "+z -z +a")

    def test_bl172_t5_a_refused_start_names_the_gates_left(self):
        with temp_dir(prefix="pl-test-bl172-t5-") as tmp:
            ctx = _round(tmp)
            fake = _Jobs()
            real_start = gate_mod.start

            def _side(root, batch, names, member=None, round_n=None):
                if list(names) == ["a"]:
                    return 2
                return real_start(
                    root, batch, names, member=member, round_n=round_n,
                )

            with fake.patched():
                with mock.patch.object(
                    gate_mod, "start", side_effect=_side,
                ):
                    code, out, err = _run(
                        ["round", ctx["batch"], "-m", "refused",
                         "--root", ctx["root"]]
                    )
            self.assertEqual(code, 2, out + err)
            self.assertEqual(" ".join(fake.log), "+z -z")
            self.assertEqual(out.splitlines()[-2:], [
                "round: gates not run: a, m",
                "round: stopped at gates (rc 2)",
            ])


if __name__ == "__main__":
    unittest.main()
