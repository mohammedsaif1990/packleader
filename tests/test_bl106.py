"""BL-106: a failed implement round lists what it left and can be tried again."""

import os
import unittest
from unittest import mock

from packleader import implement
from packleader import jobs
from packleader.agents.fallback import Attempt, RoleResult
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_implement import _fresh_put, _run_cli, _step
from tests.test_judge_run import _git, needs_git

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


BIG = "".join("line %d\n" % i for i in range(50))

CUT = "".join("line %d\n" % i for i in range(10))

FAILED_RES = RoleResult("FAILED", "muse", "m", "muse timed out", (Attempt("muse", "m", "timeout", "j-3"),))


def _set(batch, name, **fields):
    data = state.load(batch)
    state.set_step(data, "app", 1, name, **fields)
    state.save(batch, data)


def _steps(batch):
    data = state.load(batch)
    for rnd in data["members"]["app"]["rounds"]:
        if rnd["n"] == 1:
            return rnd["steps"]
    raise AssertionError("no round 1 for app")


def _write_bytes(path, text):
    with open(path, "wb") as handle:
        handle.write(text.encode())


def _repo(tmp, files):
    wt = os.path.join(tmp, "wt")
    os.mkdir(wt)
    for name, text in files.items():
        _write_bytes(os.path.join(wt, name), text)
    _git("init", "-q", cwd=wt)
    _git("config", "core.autocrlf", "false", cwd=wt)
    _git("-c", "core.autocrlf=false", "add", ".", cwd=wt)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", "commit", "-q", "-m", "init", cwd=wt)
    data = state.load(os.path.join(tmp, "root", "audit", "01-x"))
    for rnd in data["members"]["app"]["rounds"]:
        if rnd["n"] == 1:
            rnd["worktree"] = wt
    state.save(os.path.join(tmp, "root", "audit", "01-x"), data)
    return wt


def _failed_step():
    return dict(job="j-0", outcome="FAILED", detail="muse timed out", agent="muse", model="m", attempts=[])


class Bl106T1RetryTest(unittest.TestCase):
    def test_bl106_t1_failed_round_can_be_tried_again(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", **_failed_step())
            with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                code, out, _ = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 0)
            self.assertEqual(out.splitlines()[0], "job=j-9")
            self.assertIn("retry: the earlier try (job j-0) ended FAILED: muse timed out", out)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "RUNNING")
            self.assertEqual(step["job"], "j-9")
            self.assertIsInstance(step["earlier_tries"], list)
            self.assertEqual(len(step["earlier_tries"]), 1)
            item = step["earlier_tries"][0]
            self.assertEqual(item["job"], "j-0")
            self.assertEqual(item["outcome"], "FAILED")
            self.assertEqual(item["detail"], "muse timed out")


class Bl106T2DropsTest(unittest.TestCase):
    def test_bl106_t2_retry_drops_verify_and_gates(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", **_failed_step())
            _set(batch, "verify", ok=True)
            _set(batch, "gates", jobs={})
            with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                code, _, _ = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(_steps(batch)), ["implement", "put"])


class Bl106T3RefusedTest(unittest.TestCase):
    def test_bl106_t3_committed_or_unfinished_round_is_refused(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", **_failed_step())
            _set(batch, "commit", sha="abc")
            with mock.patch.object(implement.jobs, "start", return_value="j-9") as started:
                code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("is already committed", err)
            self.assertEqual(started.call_count, 0)
        with temp_dir(prefix="pl-test-bl106-") as tmp2:
            root2, batch2 = _fresh_put(tmp2)
            _set(batch2, "implement", job="j-0", outcome="RUNNING")
            with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                code, _, err = _run_cli(["implement", batch2, "--root", root2])
            self.assertEqual(code, 2)
            self.assertIn("already implemented", err)


class Bl106T4StartErrorTest(unittest.TestCase):
    def test_bl106_t4_start_error_puts_the_steps_back(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", **_failed_step())
            _set(batch, "verify", ok=True)
            before = _steps(batch)
            with mock.patch.object(implement.jobs, "start", side_effect=jobs.JobError("no slot")):
                code, _, err = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 2)
            self.assertIn("no slot", err)
            self.assertEqual(_steps(batch), before)


class Bl106T5QuickRecordTest(unittest.TestCase):
    def test_bl106_t5_quick_new_run_keeps_its_record(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", **_failed_step())

            def fake_start(root_arg, argv, cwd=None, tag=None):
                implement._record(batch, "app", 1, "DONE", "muse", "m", "done by muse", [])
                return "j-9"

            with mock.patch.object(implement.jobs, "start", side_effect=fake_start):
                code, _, _ = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 0)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual(step["outcome"], "DONE")
            self.assertEqual(step["detail"], "done by muse")
            self.assertEqual(step["job"], "j-9")
            self.assertEqual(len(step["earlier_tries"]), 1)


class Bl106T6SecondRetryTest(unittest.TestCase):
    def test_bl106_t6_second_retry_keeps_both_earlier_tries(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _set(batch, "implement", job="j-1", outcome="FAILED", detail="again", earlier_tries=[{"job": "j-0", "outcome": "FAILED"}])
            with mock.patch.object(implement.jobs, "start", return_value="j-9"):
                code, _, _ = _run_cli(["implement", batch, "--root", root])
            self.assertEqual(code, 0)
            step = _step(batch, "app", 1, "implement")
            self.assertEqual([item["job"] for item in step["earlier_tries"]], ["j-0", "j-1"])
            self.assertNotIn("earlier_tries", step["earlier_tries"][1])


class Bl106T7LeftTest(unittest.TestCase):
    @needs_git
    def test_bl106_t7_failed_run_lists_what_it_left(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            wt = _repo(tmp, {"big.py": BIG, "keep.py": "x = 1\n"})

            def fake_done(_root, _data, _role, _mode, **kw):
                return RoleResult("DONE", "muse", "m", "done by muse", ())

            with mock.patch.object(implement.fallback, "run_role", side_effect=fake_done):
                code, out, _ = _run_cli(["_role-run", batch, "app", "1", "--root", root])
            self.assertEqual(code, 0)
            self.assertNotIn("this try left", out)

            def fake_cut(_root, _data, _role, _mode, **kw):
                _write_bytes(os.path.join(kw["workdir"], "big.py"), CUT)
                _write_bytes(os.path.join(kw["workdir"], "extra.txt"), "new\n")
                return FAILED_RES

            with mock.patch.object(implement.fallback, "run_role", side_effect=fake_cut):
                code, out, _ = _run_cli(["_role-run", batch, "app", "1", "--root", root])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertIn("FAILED muse timed out", lines)
            retry = "run the same round again with: pl implement %s --member app --round 1" % batch
            idx_failed = lines.index("FAILED muse timed out")
            idx_summary = lines.index("this try left 1 changed and 1 new files in %s:" % wt)
            idx_big = lines.index("  +0 -40 big.py")
            idx_new = lines.index("  new extra.txt")
            self.assertLess(idx_failed, idx_summary)
            self.assertLess(idx_summary, idx_big)
            self.assertLess(idx_big, idx_new)
            checkout = [line for line in lines if "git checkout -- <file>" in line]
            self.assertTrue(checkout)
            self.assertLess(idx_new, lines.index(checkout[0]))
            self.assertEqual(lines[-1], retry)
            self.assertFalse([line for line in lines if "keep.py" in line])


class Bl106T8ErrorTest(unittest.TestCase):
    @needs_git
    def test_bl106_t8_error_in_the_run_lists_too(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _repo(tmp, {"big.py": BIG, "keep.py": "x = 1\n"})

            def fake(_root, _data, _role, _mode, **kw):
                _write_bytes(os.path.join(kw["workdir"], "big.py"), CUT)
                raise jobs.JobError("boom")

            with mock.patch.object(implement.fallback, "run_role", side_effect=fake):
                code, out, _ = _run_cli(["_role-run", batch, "app", "1", "--root", root])
            self.assertEqual(code, 1)
            self.assertIn("FAILED boom", out)
            self.assertIn("  +0 -40 big.py", out.splitlines())


class Bl106T9LongTest(unittest.TestCase):
    @needs_git
    def test_bl106_t9_long_lists_are_capped_and_sorted(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            files = {"big.py": BIG}
            for i in range(10):
                files["f%02d.py" % i] = "a\n"
            _repo(tmp, files)

            def fake(_root, _data, _role, _mode, **kw):
                _write_bytes(os.path.join(kw["workdir"], "big.py"), CUT)
                for i in range(10):
                    _write_bytes(os.path.join(kw["workdir"], "f%02d.py" % i), "a\nb\n")
                for i in range(6):
                    _write_bytes(os.path.join(kw["workdir"], "n%d.txt" % i), "n\n")
                return FAILED_RES

            with mock.patch.object(implement.fallback, "run_role", side_effect=fake):
                code, out, _ = _run_cli(["_role-run", batch, "app", "1", "--root", root])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            summary = [line for line in lines if "this try left 11 changed and 6 new files" in line]
            self.assertTrue(summary)
            self.assertEqual(lines[lines.index(summary[0]) + 1], "  +0 -40 big.py")
            self.assertIn("  +1 -0 f06.py", lines)
            self.assertFalse([line for line in lines if "f07.py" in line])
            self.assertIn("  and 3 more changed files", lines)
            self.assertIn("  new n3.txt", lines)
            self.assertFalse([line for line in lines if "n4.txt" in line])
            self.assertIn("  and 2 more new files", lines)


class Bl106T10NoRepoTest(unittest.TestCase):
    def test_bl106_t10_no_repository_says_so(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)

            def fake(_root, _data, _role, _mode, **kw):
                return FAILED_RES

            with mock.patch.object(implement.fallback, "run_role", side_effect=fake), mock.patch.object(implement.put, "_git", return_value=(None, "fatal: not a git repository")):
                code, out, _ = _run_cli(["_role-run", batch, "app", "1", "--root", root])
            self.assertEqual(code, 1)
            self.assertIn("could not list the files this try changed in", out)
            self.assertIn("run the same round again with: pl implement", out)


class Bl106T11RemoteTest(unittest.TestCase):
    def test_bl106_t11_remote_member_uses_the_host_git(self):
        host = object()
        calls = []

        def fake_git(host_arg, repo, *args):
            calls.append((host_arg, repo) + tuple(args))
            if args[0] == "diff":
                return ("3\t40\tbig.py", "")
            return ("", "")

        with mock.patch.object(implement.remote_git, "run_git", side_effect=fake_git):
            result = implement._left_lines("/srv/wt", host, "/b", "app", 2)
        self.assertEqual(result[0], "this try left 1 changed and 0 new files in /srv/wt:")
        self.assertEqual(result[1], "  +3 -40 big.py")
        self.assertEqual(result[-1], "run the same round again with: pl implement /b --member app --round 2")
        self.assertIn((host, "/srv/wt", "diff", "--numstat", "--no-renames", "HEAD"), calls)
        self.assertIn((host, "/srv/wt", "ls-files", "--others", "--exclude-standard"), calls)

        def fake_fail(host_arg, repo, *args):
            return (None, "ssh failed")

        with mock.patch.object(implement.remote_git, "run_git", side_effect=fake_fail):
            result = implement._left_lines("/srv/wt", host, "/b", "app", 2)
        self.assertEqual(result, ["could not list the files this try changed in /srv/wt", "run the same round again with: pl implement /b --member app --round 2"])


class Bl106T12CleanTest(unittest.TestCase):
    @needs_git
    def test_bl106_t12_clean_worktree_says_nothing_changed(self):
        with temp_dir(prefix="pl-test-bl106-") as tmp:
            root, batch = _fresh_put(tmp)
            _repo(tmp, {"big.py": BIG, "keep.py": "x = 1\n"})

            def fake(_root, _data, _role, _mode, **kw):
                return FAILED_RES

            with mock.patch.object(implement.fallback, "run_role", side_effect=fake):
                code, out, _ = _run_cli(["_role-run", batch, "app", "1", "--root", root])
            self.assertEqual(code, 1)
            self.assertIn("this try left no changed files in", out)


if __name__ == "__main__":
    unittest.main()
