"""Fallback role runs: output, classify/chain, run_role (B3c-2, T1-T5)."""

import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from packleader import jobs
from packleader.agents import fallback, template
from packleader.agents.shipped import DEFAULT_FALLBACK_PATTERNS
from tests.support import temp_dir


FAKE_SCRIPT = """\
import os
import sys
import time

sleep = os.environ.get("FAKE_SLEEP", "")
if sleep:
    try:
        time.sleep(float(sleep))
    except Exception:
        pass
out = os.environ.get("FAKE_OUT", "")
if out:
    print(out, flush=True)
name = os.environ.get("FAKE_NAME", "x")
with open("ran-%s" % name, "w", encoding="utf-8") as handle:
    handle.write(" ".join(sys.argv[1:]))
rc = os.environ.get("FAKE_RC", "0")
try:
    rc_i = int(rc)
except Exception:
    rc_i = 0
sys.exit(rc_i)
"""


def _write_fake(directory):
    path = os.path.join(directory, "fake_agent.py")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(FAKE_SCRIPT)
    return path


def _agent(script, name, out="", rc="0", sleep="", extra_rw=None, extra_env=None):
    env = {"FAKE_NAME": name, "FAKE_OUT": out, "FAKE_RC": rc}
    if sleep:
        env["FAKE_SLEEP"] = sleep
    if extra_env:
        env.update(extra_env)
    rw = list(extra_rw) if extra_rw is not None else [sys.executable, script, "{prompt}"]
    return {"rw": rw, "env": env}


def _wait_done(root, job_id, timeout=60.0):
    deadline = time.monotonic() + timeout
    while True:
        current = jobs.state(root, job_id)
        if current.name != "RUNNING":
            return current
        if time.monotonic() >= deadline:
            raise AssertionError("job still running")
        time.sleep(0.1)


class B3c2T1OutputTest(unittest.TestCase):
    def test_b3c2_t1_output(self):
        with temp_dir(prefix="pl-test-b3c2-t1-") as tmp:
            script = _write_fake(tmp)
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            workdir = os.path.join(tmp, "work")
            os.mkdir(workdir)
            job_id = jobs.start(
                root,
                [sys.executable, script, "hello"],
                cwd=workdir,
                tag="role",
                env={"FAKE_NAME": "a", "FAKE_OUT": "hello-out", "FAKE_RC": "0"},
            )
            _wait_done(root, job_id)
            self.assertIn("hello-out", jobs.output(root, job_id))
            self.assertEqual(jobs.output(root, "no-such-job"), "")


class B3c2T2ClassifyChainTest(unittest.TestCase):
    def test_b3c2_t2_classify_chain(self):
        self.assertEqual(fallback.classify("HTTP 429 Too Many", ("429",)), "fallback")
        self.assertEqual(
            fallback.classify("Error: Not Logged In; 429", ("429",)), "stop"
        )
        self.assertIsNone(fallback.classify("ok", ("429",)))
        self.assertEqual(
            fallback.classify("rate limit, please login later", ("rate limit",)),
            "fallback",
        )
        self.assertIsNone(fallback.classify("x", ("",)))
        data = {
            "roles": {
                "implementer": {
                    "agent": "a",
                    "model": "m1",
                    "fallback": ["b:m2", "c", "d:"],
                }
            }
        }
        self.assertEqual(
            fallback.chain(data, "implementer"),
            [("a", "m1", None), ("b", "m2", None), ("c", None, None), ("d", None, None)],
        )
        with self.assertRaises(template.AgentError) as ctx:
            fallback.chain({"roles": {}}, "implementer")
        self.assertIn("roles.implementer is not set", str(ctx.exception))


class B3c2T3FallbackDoneTest(unittest.TestCase):
    def test_b3c2_t3_fallback_done(self):
        with temp_dir(prefix="pl-test-b3c2-t3-") as tmp:
            script = _write_fake(tmp)
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            workdir = os.path.join(tmp, "work")
            os.mkdir(workdir)
            data = {
                "agents": {
                    "a": _agent(script, "a", out="rate limit reached", rc="1"),
                    "b": _agent(script, "b"),
                },
                "roles": {"implementer": {"agent": "a", "fallback": ["b"]}},
            }
            res = fallback.run_role(
                root, data, "implementer", "rw", workdir=workdir, prompt="hi", poll_s=0.1
            )
            self.assertEqual(res.outcome, "DONE")
            self.assertEqual(res.agent, "b")
            self.assertEqual([a.verdict for a in res.attempts], ["fallback", "done"])
            self.assertTrue(res.detail.endswith("after fallback"))
            self.assertTrue(os.path.exists(os.path.join(workdir, "ran-b")))

    def test_bl26_t3_attempt_job_ids(self):
        with temp_dir(prefix="pl-test-b3c2-t3-") as tmp:
            script = _write_fake(tmp)
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            workdir = os.path.join(tmp, "work")
            os.mkdir(workdir)
            data = {
                "agents": {
                    "a": _agent(script, "a", out="rate limit reached", rc="1"),
                    "b": _agent(script, "b"),
                },
                "roles": {"implementer": {"agent": "a", "fallback": ["b"]}},
            }
            res = fallback.run_role(
                root, data, "implementer", "rw", workdir=workdir, prompt="hi", poll_s=0.1
            )
            self.assertEqual([a.verdict for a in res.attempts], ["fallback", "done"])
            ids = [a.job_id for a in res.attempts]
            self.assertEqual(len(ids), 2)
            for job_id in ids:
                self.assertIsInstance(job_id, str)
                self.assertTrue(job_id)
                self.assertTrue(
                    os.path.exists(
                        os.path.join(root, ".packleader", "jobs", job_id + ".json")
                    )
                )
            self.assertNotEqual(ids[0], ids[1])


class B3c2T4StopFailedExhaustedTimeoutTest(unittest.TestCase):
    def test_b3c2_t4_stop_failed_exhausted_timeout(self):
        with temp_dir(prefix="pl-test-b3c2-t4-") as tmp:
            script = _write_fake(tmp)

            def _run(agents, roles, **kwargs):
                root = tempfile.mkdtemp(prefix="pl-test-b3c2-t4-root-", dir=tmp)
                workdir = tempfile.mkdtemp(prefix="pl-test-b3c2-t4-work-", dir=tmp)
                data = {"agents": agents, "roles": roles}
                params = {"poll_s": 0.1}
                params.update(kwargs)
                res = fallback.run_role(
                    root, data, "implementer", "rw", workdir=workdir, prompt="hi", **params
                )
                return (res, workdir)

            res, workdir = _run(
                {
                    "a": _agent(script, "a", out="Unauthorized and 429", rc="1"),
                    "b": _agent(script, "b"),
                },
                {"implementer": {"agent": "a", "fallback": ["b"]}},
            )
            self.assertEqual(res.outcome, "FAILED")
            self.assertEqual([a.verdict for a in res.attempts], ["stop"])
            self.assertFalse(os.path.exists(os.path.join(workdir, "ran-b")))

            res, _ = _run(
                {"a": _agent(script, "a", out="boom", rc="2")},
                {"implementer": {"agent": "a"}},
            )
            self.assertEqual(res.outcome, "FAILED")
            self.assertEqual([a.verdict for a in res.attempts], ["failed"])

            res, _ = _run(
                {"a": _agent(script, "a", out="429", rc="1")},
                {"implementer": {"agent": "a", "fallback": []}},
            )
            self.assertEqual(res.outcome, "FAILED")
            self.assertEqual(res.detail, "a hit a limit and no fallback is left")

            res, workdir = _run(
                {
                    "a": _agent(script, "a", sleep="30"),
                    "b": _agent(script, "b"),
                },
                {"implementer": {"agent": "a", "fallback": ["b"]}},
                timeout_s=2,
            )
            self.assertEqual(res.outcome, "FAILED")
            self.assertEqual([a.verdict for a in res.attempts], ["timeout"])
            self.assertFalse(os.path.exists(os.path.join(workdir, "ran-b")))


class B3c2T5UnknownAgentModelTest(unittest.TestCase):
    def test_b3c2_t5_unknown_agent_model(self):
        with temp_dir(prefix="pl-test-b3c2-t5-") as tmp:
            script = _write_fake(tmp)
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            workdir = os.path.join(tmp, "work")
            os.mkdir(workdir)
            data = {
                "agents": {"a": _agent(script, "a", out="429", rc="1")},
                "roles": {"implementer": {"agent": "a", "fallback": ["nosuch"]}},
            }
            with self.assertRaises(template.AgentError):
                fallback.run_role(
                    root, data, "implementer", "rw", workdir=workdir, prompt="hi", poll_s=0.1
                )
            root2 = os.path.join(tmp, "root2")
            os.mkdir(root2)
            workdir2 = os.path.join(tmp, "work2")
            os.mkdir(workdir2)
            data2 = {
                "agents": {
                    "a": _agent(
                        script, "a", extra_rw=[sys.executable, script, "{model}", "{prompt}"]
                    )
                },
                "roles": {"implementer": {"agent": "a", "model": "m9"}},
            }
            res = fallback.run_role(
                root2, data2, "implementer", "rw", workdir=workdir2, prompt="hi", poll_s=0.1
            )
            self.assertEqual(res.outcome, "DONE")
            with open(os.path.join(workdir2, "ran-a"), encoding="utf-8") as handle:
                self.assertIn("m9", handle.read())


class BL27T1ClassifyWindowTest(unittest.TestCase):
    def test_bl27_t1_window_and_patterns(self):
        self.assertEqual(
            fallback.classify(
                "fatal: not a git repository\n"
                "fixing the login handler\n"
                "Error: usage limit reached",
                DEFAULT_FALLBACK_PATTERNS,
            ),
            "fallback",
        )
        pats = ("429",)
        self.assertIsNone(
            fallback.classify('File "app", line 429, in run', pats)
        )
        self.assertIsNone(
            fallback.classify("main" + chr(58) + "429: error", pats)
        )
        self.assertIsNone(fallback.classify("used 14290 tokens", pats))
        self.assertEqual(
            fallback.classify("HTTP 429 Too Many", pats), "fallback"
        )
        self.assertEqual(fallback.classify("status 429", pats), "fallback")
        head_stop = "\n".join(["Unauthorized"] + ["ok"] * 41 + ["rate limit"])
        self.assertEqual(
            fallback.classify(head_stop, ("rate limit",)), "fallback"
        )
        tail_ok = "\n".join(["rate limit"] + ["ok"] * 41)
        self.assertIsNone(fallback.classify(tail_ok, ("rate limit",)))


class BL27T2ExitZeroTest(unittest.TestCase):
    def test_bl27_t2_exit_zero_checked(self):
        with temp_dir(prefix="pl-test-bl27-t2-") as tmp:
            script = _write_fake(tmp)
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            workdir = os.path.join(tmp, "work")
            os.mkdir(workdir)
            data = {
                "agents": {
                    "a": _agent(
                        script,
                        "a",
                        out="working\nError: usage limit reached",
                        rc="0",
                    ),
                    "b": _agent(script, "b"),
                },
                "roles": {"implementer": {"agent": "a", "fallback": ["b"]}},
            }
            res = fallback.run_role(
                root, data, "implementer", "rw", workdir=workdir, prompt="hi", poll_s=0.1
            )
            self.assertEqual(res.outcome, "DONE")
            self.assertEqual([a.verdict for a in res.attempts], ["fallback", "done"])
            self.assertTrue(os.path.exists(os.path.join(workdir, "ran-b")))
            root2 = os.path.join(tmp, "root2")
            os.mkdir(root2)
            workdir2 = os.path.join(tmp, "work2")
            os.mkdir(workdir2)
            out2 = "hit a rate limit earlier\n" + "\n".join(["step"] * 8)
            data2 = {
                "agents": {
                    "a": _agent(script, "a", out=out2, rc="0"),
                    "b": _agent(script, "b"),
                },
                "roles": {"implementer": {"agent": "a", "fallback": ["b"]}},
            }
            res2 = fallback.run_role(
                root2,
                data2,
                "implementer",
                "rw",
                workdir=workdir2,
                prompt="hi",
                poll_s=0.1,
            )
            self.assertEqual(res2.outcome, "DONE")
            self.assertEqual([a.verdict for a in res2.attempts], ["done"])
            self.assertFalse(os.path.exists(os.path.join(workdir2, "ran-b")))


class BL27T3ResolveUpFrontTest(unittest.TestCase):
    def test_bl27_t3_resolve_up_front(self):
        with temp_dir(prefix="pl-test-bl27-t3-") as tmp:
            script = _write_fake(tmp)
            for fb in (["nosuch"], [":m"]):
                root = tempfile.mkdtemp(prefix="pl-test-bl27-t3-root-", dir=tmp)
                workdir = tempfile.mkdtemp(prefix="pl-test-bl27-t3-work-", dir=tmp)
                data = {
                    "agents": {"a": _agent(script, "a", out="429", rc="1")},
                    "roles": {"implementer": {"agent": "a", "fallback": fb}},
                }
                with self.assertRaises(template.AgentError):
                    fallback.run_role(
                        root,
                        data,
                        "implementer",
                        "rw",
                        workdir=workdir,
                        prompt="hi",
                        poll_s=0.1,
                    )
                self.assertFalse(os.path.exists(os.path.join(workdir, "ran-a")))
                jobs_dir = os.path.join(root, ".packleader", "jobs")
                if os.path.isdir(jobs_dir):
                    leftovers = [
                        name
                        for name in os.listdir(jobs_dir)
                        if name.endswith(".json")
                    ]
                    self.assertEqual(leftovers, [])


class BL27T4ErrorsKeptTest(unittest.TestCase):
    def test_bl27_t4_errors_kept(self):
        with temp_dir(prefix="pl-test-bl27-t4-") as tmp:
            script = _write_fake(tmp)
            root = tempfile.mkdtemp(prefix="pl-test-bl27-t4-root-", dir=tmp)
            workdir = tempfile.mkdtemp(prefix="pl-test-bl27-t4-work-", dir=tmp)
            data = {
                "agents": {
                    "a": _agent(script, "a", out="429", rc="1"),
                    "b": _agent(script, "b"),
                },
                "roles": {"implementer": {"agent": "a", "fallback": ["b"]}},
            }
            real = template.run_and_wait
            calls = {"n": 0}

            def _se(*args, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    return real(*args, **kwargs)
                raise jobs.JobError("cannot start")

            with mock.patch.object(template, "run_and_wait", side_effect=_se):
                res = fallback.run_role(
                    root,
                    data,
                    "implementer",
                    "rw",
                    workdir=workdir,
                    prompt="hi",
                    poll_s=0.1,
                )
            self.assertEqual(res.outcome, "FAILED")
            self.assertEqual([a.verdict for a in res.attempts], ["fallback", "error"])
            self.assertTrue(res.attempts[0].job_id)
            self.assertEqual(res.attempts[1].job_id, "")
            self.assertIn("cannot start", res.detail)
            root2 = tempfile.mkdtemp(prefix="pl-test-bl27-t4-root2-", dir=tmp)
            workdir2 = tempfile.mkdtemp(prefix="pl-test-bl27-t4-work2-", dir=tmp)
            data2 = {
                "agents": {"a": _agent(script, "a", out="429", rc="1")},
                "roles": {"implementer": {"agent": "a"}},
            }
            with mock.patch.object(
                fallback.jobs, "output", side_effect=OSError("gone")
            ):
                res2 = fallback.run_role(
                    root2,
                    data2,
                    "implementer",
                    "rw",
                    workdir=workdir2,
                    prompt="hi",
                    poll_s=0.1,
                )
            self.assertEqual(res2.outcome, "FAILED")
            self.assertEqual([a.verdict for a in res2.attempts], ["error"])
            self.assertTrue(res2.attempts[0].job_id)


class BL27T5TimeoutDetailTest(unittest.TestCase):
    def test_bl27_t5_timeout_unstoppable_detail(self):
        with temp_dir(prefix="pl-test-bl27-t5-") as tmp:
            script = _write_fake(tmp)
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            workdir = os.path.join(tmp, "work")
            os.mkdir(workdir)
            data = {
                "agents": {"a": _agent(script, "a")},
                "roles": {"implementer": {"agent": "a"}},
            }
            running = template.RunResult("j9", "RUNNING", None, 3.0, True)
            with mock.patch.object(template, "run_and_wait", return_value=running):
                res = fallback.run_role(
                    root,
                    data,
                    "implementer",
                    "rw",
                    workdir=workdir,
                    prompt="hi",
                    poll_s=0.1,
                )
            self.assertEqual(res.outcome, "FAILED")
            self.assertEqual([a.verdict for a in res.attempts], ["timeout"])
            self.assertIn("could not be stopped (job j9)", res.detail)


if __name__ == "__main__":
    unittest.main()
