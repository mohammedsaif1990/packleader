"""BL-75b2b `pl verify` checks a remote round on the member's host (T1-T8)."""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from packleader import verify as verify_mod
from packleader import verify_remote
from packleader.jobs import JobError
from packleader.jobs import JobState
from packleader.pipeline import state
from packleader.product import Host
from tests.support import temp_dir


SHA40 = "abc123" * 6 + "abcd"
BASE_SHA = "0" * 40

_TEST_CMD = '"%s" -c "import sys; sys.exit(1)" {tests}' % sys.executable

APP_TOML = """\
version = "0.0.1"
schema = 1
product = "demo"

[members.app]
role = "app"
base = "main"
"""

_UNIFIED_A = """\
diff --git a/src/a.py b/src/a.py
--- a/src/a.py
+++ b/src/a.py
@@ -1,0 +1,2 @@
+x
+y"""

_UNIFIED_X = """\
diff --git a/tests/test_x.py b/tests/test_x.py
--- a/tests/test_x.py
+++ b/tests/test_x.py
@@ -1,0 +1,2 @@
+def test_x():
+    pass"""


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_pack(root, os_name="linux", verify_extra="", test_cmd=_TEST_CMD):
    if os_name == "windows":
        member_path = "C:/work/app"
        work_root = "C:/work"
    else:
        member_path = "/srv/app"
        work_root = "/srv"
    pack_dir = os.path.join(root, ".packleader")
    os.makedirs(pack_dir, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[hosts.box]",
        'ssh = "box"',
        'os = "%s"' % os_name,
        'work_root = "%s"' % work_root,
        "",
        "[members.app]",
        'role = "app"',
        'base = "main"',
        'path = "%s"' % member_path,
        'host = "box"',
        "test_cmd = %s" % json.dumps(test_cmd),
    ]
    if verify_extra:
        lines.append(verify_extra)
    lines.append("")
    _write(os.path.join(pack_dir, "product.toml"), "\n".join(lines))


def _write_local_pack(root, test_cmd=_TEST_CMD):
    pack_dir = os.path.join(root, ".packleader")
    os.makedirs(pack_dir, exist_ok=True)
    _write(
        os.path.join(pack_dir, "product.toml"),
        APP_TOML + "test_cmd = %s\n" % json.dumps(test_cmd),
    )


def _open_remote(tmp, os_name="linux", verify_extra="", host="box",
                 worktree=None, local_member=False):
    root = os.path.join(tmp, "root")
    os.makedirs(root, exist_ok=True)
    if local_member:
        _write_local_pack(root)
        default_wt = os.path.join(tmp, "missing")
    else:
        _write_pack(root, os_name=os_name, verify_extra=verify_extra)
        if os_name == "windows":
            default_wt = "C:/work/app-wt/fix1"
        else:
            default_wt = "/srv/app-wt/fix1"
    batch = os.path.join(root, "audit", "01-x")
    os.makedirs(batch, exist_ok=True)
    data = state.load(batch)
    n = state.add_round(
        data,
        "app",
        brief="briefs/brief_app_r1.md",
        brief_sha1="s",
        worktree=default_wt if worktree is None else worktree,
        branch="b",
        base_sha=BASE_SHA,
        host=host,
    )
    state.set_step(
        data, "app", n, "put",
        dest=".packleader/run/brief_app_r1.md",
    )
    state.set_step(data, "app", n, "implement")
    state.save(batch, data)
    state.write_tracker(batch, data)
    return root, batch


def _pairs(brief="brief\n", report="done\n", numstat="2\t0\tsrc/a.py",
           unified=_UNIFIED_A, tree=SHA40, show_body=None, cr="",
           extra=()):
    items = [
        ("write-tree", tree + "\n__PL_RC=0"),
        ("--numstat", numstat + "\n__PL_RC=0"),
        ("sort -u", cr + "\n__PL_RC=0"),
        ("--unified=0", unified + "\n__PL_RC=0"),
        ("brief_app_r1", brief + "\n__PL_RC=0"),
        ("report_app_r1", report + "\n__PL_RC=0"),
    ]
    if show_body == "RC1":
        items.append((tree + ":tests/test_x.py", "__PL_RC=1"))
    elif show_body is not None:
        items.append(
            (tree + ":tests/test_x.py", show_body + "\n__PL_RC=0")
        )
    items.extend(extra)
    return items


class _FakeRemote:
    def __init__(self, pairs):
        self.pairs = list(pairs)
        self.texts = []

    def __call__(self, host, text):
        self.texts.append(text)
        for sub, reply in self.pairs:
            if sub in text:
                if isinstance(reply, Exception):
                    raise reply
                return reply
        return "__PL_RC=0"


@contextlib.contextmanager
def _patched_remote(pairs):
    fake = _FakeRemote(pairs)
    with mock.patch("packleader.remote_git._remote", fake):
        yield fake


@contextlib.contextmanager
def _patched_jobs(start_return="j1", state_reply=None, output_text="",
                  start_exc=None):
    if state_reply is None:
        state_reply = JobState("DONE", 1, "")
    if start_exc is None:
        start_patcher = mock.patch.object(
            verify_remote.jobs, "start", return_value=start_return
        )
    else:
        start_patcher = mock.patch.object(
            verify_remote.jobs, "start", side_effect=start_exc
        )
    with start_patcher as started, mock.patch.object(
        verify_remote.jobs, "state", return_value=state_reply
    ) as stated, mock.patch.object(
        verify_remote.jobs, "output", return_value=output_text
    ) as outputed, mock.patch.object(
        verify_remote.jobs, "stop", return_value=True
    ) as stopped:
        yield (started, stated, outputed, stopped)


def _cap_run(root, batch, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = verify_mod.run(root, batch, member="app", **kwargs)
    return code, out.getvalue(), err.getvalue()


def _step(batch, member="app", n=1):
    data = state.load(batch)
    for rnd in data["members"][member]["rounds"]:
        if rnd.get("n") == n:
            return rnd["steps"]["verify"]
    raise AssertionError("no round %s for %s" % (n, member))


class T1StaticOkTest(unittest.TestCase):
    def test_bl75b2b_t1_static_ok(self):
        with temp_dir(prefix="pl-test-bl75b2b-t1-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs()
            with _patched_remote(pairs) as fake, _patched_jobs() as jobs:
                started = jobs[0]
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 0, out + err)
            self.assertEqual(started.call_count, 0)
            step = _step(batch)
            self.assertEqual(step["outcome"], "ok")
            self.assertEqual(step["stat"]["files"], 1)
            self.assertEqual(step["stat"]["added"], 2)
            self.assertEqual(step["tree"], SHA40)


class T2ReportMissingTest(unittest.TestCase):
    def test_bl75b2b_t2_report_missing_and_untested(self):
        with temp_dir(prefix="pl-test-bl75b2b-t2-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs(brief="- T1 do the thing\n")
            pairs = [
                (sub, "__PL_RC=1") if sub == "report_app_r1" else (sub, reply)
                for sub, reply in pairs
            ]
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL report .packleader/run/report_app_r1.md"
                " is missing or empty",
                out,
            )
            self.assertIn(
                "FAIL brief has test bullets but no test file changed", out
            )


class T3TestBodyTest(unittest.TestCase):
    def test_bl75b2b_t3_test_body_read_from_tree(self):
        with temp_dir(prefix="pl-test-bl75b2b-t3a-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs(
                report="test_foo passes\n",
                numstat="5\t0\ttests/test_x.py",
                unified=_UNIFIED_X,
                show_body="def test_foo():\n    pass",
            )
            with _patched_remote(pairs) as fake, _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 0, out + err)
            combined = "\n".join(fake.texts)
            self.assertIn(SHA40 + ":tests/test_x.py", combined)
        with temp_dir(prefix="pl-test-bl75b2b-t3b-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs(
                report="test_foo passes\n",
                numstat="5\t0\ttests/test_x.py",
                unified=_UNIFIED_X,
                show_body="def test_other():\n    pass",
            )
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL report names test_foo,"
                " which no changed test file contains",
                out,
            )


class T4RedOnBaseTest(unittest.TestCase):
    def test_bl75b2b_t4_red_on_base_ok(self):
        with temp_dir(prefix="pl-test-bl75b2b-t4-") as tmp:
            root, batch = _open_remote(tmp)
            red = "/srv/app-wt/.redbase-fix1-r1"
            pairs = _pairs(
                report="done\n",
                numstat="3\t0\ttests/test_x.py",
                unified=_UNIFIED_X,
                extra=(
                    ("worktree add", "__PL_RC=0"),
                    ("checkout", "__PL_RC=0"),
                ),
            )
            with _patched_remote(pairs) as fake, _patched_jobs(
                output_text="f() = 2\n"
            ) as jobs:
                started = jobs[0]
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 0, out + err)
            self.assertIn("red-on-base: ok (rc 1)", out)
            self.assertEqual(started.call_count, 1)
            kwargs = started.call_args[1]
            self.assertEqual(kwargs.get("cwd"), red)
            self.assertEqual(kwargs.get("host"), "box")
            combined = "\n".join(fake.texts)
            self.assertIn("worktree add --detach", combined)
            self.assertIn(red, combined)
            self.assertIn(
                "checkout " + SHA40 + " -- tests/test_x.py", combined
            )
            add_at = next(
                pos for pos, text in enumerate(fake.texts)
                if "worktree add --detach" in text
            )
            self.assertTrue(
                any(
                    "worktree remove --force" in text
                    for text in fake.texts[add_at + 1:]
                )
            )


def _red_pairs():
    return _pairs(
        report="done\n",
        numstat="3\t0\ttests/test_x.py",
        unified=_UNIFIED_X,
        extra=(
            ("worktree add", "__PL_RC=0"),
            ("checkout", "__PL_RC=0"),
        ),
    )


class T5RedOutcomesTest(unittest.TestCase):
    def test_bl75b2b_t5_red_passes_and_timeout(self):
        with temp_dir(prefix="pl-test-bl75b2b-t5a-") as tmp:
            root, batch = _open_remote(tmp)
            with _patched_remote(_red_pairs()), _patched_jobs(
                state_reply=JobState("DONE", 0, ""),
                output_text="f() = 1\n",
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "FAIL new tests pass on base (red-on-base rc 0)", out
            )
        with temp_dir(prefix="pl-test-bl75b2b-t5b-") as tmp:
            root, batch = _open_remote(tmp)
            clock = [1000.0]

            def _fake_clock():
                return clock[0]

            def _fake_sleep(seconds):
                clock[0] += 1.0

            with _patched_remote(_red_pairs()), _patched_jobs(
                state_reply=JobState("RUNNING", None, ""),
                output_text="",
            ) as jobs, mock.patch.object(
                verify_mod, "_RED_TIMEOUT_S", 0.01
            ), mock.patch.object(
                verify_remote.red_run, "__defaults__",
                (_fake_clock, _fake_sleep, 0),
            ):
                stopped = jobs[3]
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL red-on-base timed out after", out)
            self.assertEqual(stopped.call_count, 1)
        with temp_dir(prefix="pl-test-bl75b2b-t5c-") as tmp:
            root, batch = _open_remote(tmp)
            with _patched_remote(_red_pairs()), _patched_jobs(
                start_exc=JobError("nope"),
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL red-on-base: nope", out)
        with temp_dir(prefix="pl-test-bl75b2b-t5d-") as tmp:
            root, batch = _open_remote(tmp)
            with _patched_remote(_red_pairs()), _patched_jobs(
                state_reply=JobState("DIED", None, "boom"),
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL red-on-base: host job died: boom", out)
            self.assertNotIn("red-on-base: ok", out)


class T6EolTest(unittest.TestCase):
    def test_bl75b2b_t6_eol(self):
        with temp_dir(prefix="pl-test-bl75b2b-t6a-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs(cr="src/a.py")
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL src/a.py: added line ends with CR", out)
        with temp_dir(prefix="pl-test-bl75b2b-t6b-") as tmp:
            root, batch = _open_remote(tmp, os_name="windows")
            pairs = _pairs()
            with _patched_remote(pairs) as fake, _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 0, out + err)
            fails = [
                line for line in out.splitlines()
                if line.startswith("FAIL ")
            ]
            self.assertEqual(fails, [])
            self.assertIn("FLAG eol: not checked on this host", out)
        with temp_dir(prefix="pl-test-bl75b2b-t6c-") as tmp:
            root, batch = _open_remote(
                tmp, verify_extra='[verify]\neol = "off"'
            )
            pairs = _pairs()
            with _patched_remote(pairs) as fake, _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 0, out + err)
            combined = "\n".join(fake.texts)
            self.assertNotIn("sort -u", combined)
            self.assertNotIn("awk", combined)


class T7HostMismatchTest(unittest.TestCase):
    def test_bl75b2b_t7_host_mismatch_and_fingerprint(self):
        with temp_dir(prefix="pl-test-bl75b2b-t7a-") as tmp:
            root, batch = _open_remote(tmp, local_member=True, host="box")
            with _patched_remote([]) as fake:
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 2)
            self.assertIn("but the member is local", err)
            self.assertEqual(fake.texts, [])
        with temp_dir(prefix="pl-test-bl75b2b-t7b-") as tmp:
            root, batch = _open_remote(tmp, host="other")
            with _patched_remote([]) as fake:
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 2)
            self.assertIn("but the member is on box", err)
            self.assertEqual(fake.texts, [])
        with temp_dir(prefix="pl-test-bl75b2b-t7c-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = [("write-tree", "__PL_RC=1")]
            with _patched_remote(pairs) as fake:
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 2)
            self.assertIn("cannot fingerprint remote worktree", err)
            combined = "\n".join(fake.texts)
            self.assertNotIn("diff", combined)


def _posix_host():
    return Host(
        name="box",
        ssh="box",
        os="linux",
        shell="posix",
        work_root="/srv",
        live_paths=(),
    )


class T8HelpersTest(unittest.TestCase):
    def test_bl75b2b_t8_helpers_and_local_unchanged(self):
        from packleader import remote_git

        host = _posix_host()
        with mock.patch(
            "packleader.remote_git._remote",
            _FakeRemote([("cat", "hello\n__PL_RC=0")]),
        ):
            self.assertEqual(remote_git.cat(host, "/srv/x.md"), "hello")
        with mock.patch(
            "packleader.remote_git._remote",
            _FakeRemote([("cat", "__PL_RC=1")]),
        ):
            self.assertIsNone(remote_git.cat(host, "/srv/x.md"))
        with mock.patch(
            "packleader.remote_git._remote",
            _FakeRemote([("cat", JobError("down"))]),
        ):
            self.assertIsNone(remote_git.cat(host, "/srv/x.md"))
        with mock.patch(
            "packleader.remote_git._remote",
            _FakeRemote([("rm", JobError("down"))]),
        ):
            self.assertIsNone(remote_git.rmtree(host, "/srv/x.md"))
        with temp_dir(prefix="pl-test-bl75b2b-t8-") as tmp:
            root, batch = _open_remote(tmp, local_member=True, host=None)
            with _patched_remote([]) as fake:
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 2)
            self.assertIn("is not a directory", err)
            self.assertEqual(fake.texts, [])
