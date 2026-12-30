"""BL-136c: a FAILED try that wrote its report says so."""

import os
import subprocess
import unittest
from unittest import mock

from packleader import implement
from packleader.agents.fallback import Attempt, RoleResult
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_bl136a import _repo, _start, DONE_RES
from tests.test_implement import _fresh_put, _run_cli, _step
from tests.test_judge_run import needs_git

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


DIED_RES = RoleResult(
    "FAILED", "muse", "m", "muse failed (state DIED, rc None)",
    (Attempt("muse", "m", "failed", "j-2"),),
)

REPORT_NAME = "report_app_r1.md"


def _write_report(wt, text):
    folder = os.path.join(wt, ".packleader", "run")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, REPORT_NAME), "wb") as handle:
        handle.write(text.encode())


def _head(wt):
    proc = subprocess.run(
        ["git", "-C", wt, "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    return proc.stdout.decode().strip()


def _set_base(batch, sha):
    data = state.load(batch)
    for rnd in data["members"]["app"]["rounds"]:
        if rnd["n"] == 1:
            rnd["base_sha"] = sha
    state.save(batch, data)


@needs_git
class ReportWrittenTest(unittest.TestCase):
    def test_bl136c_t1_report_written_counts(self):
        with temp_dir(prefix="pl-test-bl136c-t1-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)

            def fn(*args, **kwargs):
                _write_report(wt, "done\n")
                return DIED_RES

            with mock.patch.object(
                implement.fallback, "run_role", side_effect=fn
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 1)
            self.assertIn(
                "FAILED muse failed (state DIED, rc None); report written",
                out,
            )
            self.assertIn(
                "the implementer wrote its report "
                ".packleader/run/report_app_r1.md before the job ended",
                out,
            )
            step = _step(batch, "app", 1, "implement")
            self.assertTrue(step["detail"].endswith("; report written"))

    def test_bl136c_t2_earlier_report_does_not_count(self):
        with temp_dir(prefix="pl-test-bl136c-t2-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            _write_report(wt, "old\n")

            def fn(*args, **kwargs):
                return DIED_RES

            with mock.patch.object(
                implement.fallback, "run_role", side_effect=fn
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 1)
            self.assertNotIn("report written", out)

    def test_bl136c_t3_rewritten_report_counts(self):
        with temp_dir(prefix="pl-test-bl136c-t3-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)
            _write_report(wt, "old\n")

            def fn(*args, **kwargs):
                _write_report(wt, "new\n")
                return DIED_RES

            with mock.patch.object(
                implement.fallback, "run_role", side_effect=fn
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 1)
            self.assertIn("report written", out)

    def test_bl136c_t4_done_run_never_counts(self):
        with temp_dir(prefix="pl-test-bl136c-t4-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"ok.py": "x = 1\n"})
            _set_base(batch, _head(wt))
            _start(batch, root)

            def fn(*args, **kwargs):
                _write_report(wt, "done\n")
                with open(os.path.join(wt, "ok.py"), "wb") as handle:
                    handle.write(b"x = 2\n")
                return DONE_RES

            with mock.patch.object(
                implement.fallback, "run_role", side_effect=fn
            ):
                code, out, _ = _run_cli(
                    ["_role-run", batch, "app", "1", "--root", root]
                )
            self.assertEqual(code, 0)
            self.assertNotIn("report written", out)

    def test_bl136c_t5_report_text_remote(self):
        host = object()
        with mock.patch.object(
            implement.remote_git, "cat", return_value="done\n"
        ) as cat:
            self.assertEqual(
                implement._report_text(
                    "/w", host, ".packleader/run/report_app_r1.md"
                ),
                "done\n",
            )
            cat.assert_called_with(
                host, "/w/.packleader/run/report_app_r1.md"
            )
        with mock.patch.object(
            implement.remote_git, "cat", return_value="  \n"
        ):
            self.assertIsNone(
                implement._report_text(
                    "/w", host, ".packleader/run/report_app_r1.md"
                )
            )


if __name__ == "__main__":
    unittest.main()
