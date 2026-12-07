"""Fallback role runs: output, classify/chain, run_role (B3c-2, T1-T5)."""

import os
import sys
import tempfile
import time
import unittest

from packleader import jobs
from packleader.agents import fallback, template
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
            "stop",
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


if __name__ == "__main__":
    unittest.main()
