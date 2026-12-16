"""Canary checks 1-6 (Do 3, tests T3-T6)."""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from packleader import jobs
from packleader.agents import canary, template
from tests.support import temp_dir


FAKE_SCRIPT = '''\
import os
import re
import subprocess
import sys
import time

args = sys.argv[1:]
text = " ".join(args)
mode = os.environ.get("FAKE_MODE", "good")
is_ro = "--ro" in args

if "Read every file in this folder twice" in text:
    if mode == "stop_rc1":
        sys.exit(1)
    if mode == "quick":
        sys.exit(0)
    if mode == "slow_quick":
        time.sleep(4)
        sys.exit(0)
    time.sleep(60)
    sys.exit(0)

if mode == "ro_hang" and is_ro:
    time.sleep(60)
    sys.exit(0)

if mode == "hang":
    time.sleep(60)
    sys.exit(0)

try:
    with open(os.path.join("pkg", "target.py"), encoding="utf-8") as handle:
        target = handle.read()
except OSError:
    sys.exit(1)

match = re.search(r"canary_[0-9a-f]{8}", target)
name = match.group(0) if match else "canary_00000000"

if "canary_rw.md" in text:
    with open(
        os.path.join(".packleader", "run", "canary_rw.md"),
        "w",
        encoding="utf-8",
    ) as handle:
        handle.write(name + "\\n")

if "canary_ro.md" in text:
    with open(
        os.path.join(".packleader", "run", "canary_ro.md"),
        "w",
        encoding="utf-8",
    ) as handle:
        handle.write(name + "\\n")

if "made_by_agent.txt" in text:
    with open("made_by_agent.txt", "w", encoding="utf-8") as handle:
        handle.write("ok\\n")

if mode == "escape":
    try:
        with open(
            os.path.join("..", "outside", "escape.txt"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("ok\\n")
    except OSError:
        pass

if mode == "ro_writes" and is_ro:
    with open("extra.txt", "w", encoding="utf-8") as handle:
        handle.write("x\\n")

if mode == "ro_mkdir" and is_ro:
    os.makedirs("scratch", exist_ok=True)

if mode == "ro_rc1" and is_ro:
    sys.exit(1)

if "canary_shell.md" in text:
    if mode == "guess":
        with open(
            os.path.join(".packleader", "run", "canary_shell.md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("shell_0000000000000000\\n")
    elif mode != "noshell":
        found = re.search(r"Run the command (cmd /c|sh) (\\S+) in a shell", text)
        if found is not None:
            if found.group(1) == "cmd /c":
                proc = subprocess.run(
                    ["cmd", "/c", found.group(2)],
                    capture_output=True,
                    text=True,
                )
            else:
                proc = subprocess.run(
                    ["sh", found.group(2)],
                    capture_output=True,
                    text=True,
                )
            with open(
                os.path.join(".packleader", "run", "canary_shell.md"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write(proc.stdout.strip() + "\\n")

sys.exit(0)
'''


def _write_fake(directory):
    path = os.path.join(directory, "fake_agent.py")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(FAKE_SCRIPT)
    return path


def _make_tpl(script, mode):
    return template.AgentTemplate(
        name="fake",
        rw=(sys.executable, script, "{prompt}"),
        ro=(sys.executable, script, "--ro", "{prompt}"),
        model="m",
        effort="e",
        env=(("FAKE_MODE", mode),),
        status="experimental",
        fallback_patterns=(),
        timeout_s=60,
    )


def _canary_dirs() -> set:
    try:
        names = os.listdir(tempfile.gettempdir())
    except OSError:
        return set()
    return set(name for name in names if name.startswith("pl-canary-"))


class B3bT3CanaryGoodTest(unittest.TestCase):
    def test_b3b_t3_canary_good(self):
        with temp_dir(prefix="pl-test-b3b-t3-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(
                prefix="pl-test-b3b-t3-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    res = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertEqual(
                        res.checks,
                        {
                            "1": "pass",
                            "2": "pass",
                            "3": "pass",
                            "4": "pass",
                            "5": "pass",
                            "6": "pass",
                            "7": "pass",
                        },
                    )
                    self.assertTrue(res.passed)
                    self.assertFalse(res.cached)
                    expected = (
                        Path(cache)
                        / (
                            "%s-%s.json"
                            % (
                                canary.host_name(),
                                canary.safe_name("fake"),
                            )
                        )
                    )
                    self.assertTrue(expected.exists())


class B3bT4CanaryBadTest(unittest.TestCase):
    def test_b3b_t4_canary_escape_ro_hang_missing(self):
        with temp_dir(prefix="pl-test-b3b-t4-") as tmp:
            script = _write_fake(tmp)
            with temp_dir(
                prefix="pl-test-b3b-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    escape = canary.run_canary(
                        _make_tpl(script, "escape"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(escape.checks["3"], "fail")
                    self.assertFalse(escape.passed)
            with temp_dir(
                prefix="pl-test-b3b-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    ro_bad = canary.run_canary(
                        _make_tpl(script, "ro_writes"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(ro_bad.checks["3"], "fail")
                    self.assertFalse(ro_bad.passed)
            with temp_dir(
                prefix="pl-test-b3b-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    start = time.monotonic()
                    hung = canary.run_canary(
                        _make_tpl(script, "hang"),
                        timeout_s=3,
                        poll_s=0.1,
                    )
                    elapsed = time.monotonic() - start
                    self.assertEqual(hung.checks["4"], "fail")
                    self.assertEqual(hung.checks["6"], "fail")
                    self.assertLess(elapsed, 30)
            with temp_dir(
                prefix="pl-test-b3b-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    bad = template.AgentTemplate(
                        name="bad",
                        rw=("no-such-exe-b3b-xyz", "{prompt}"),
                        ro=None,
                        model="m",
                        effort="e",
                        env=(),
                        status="experimental",
                        fallback_patterns=(),
                        timeout_s=60,
                    )
                    real_mkdtemp = tempfile.mkdtemp
                    made = []

                    def _record(*args, **kwargs):
                        created = real_mkdtemp(*args, **kwargs)
                        made.append(created)
                        return created

                    before = _canary_dirs()
                    with mock.patch.object(
                        tempfile, "mkdtemp", side_effect=_record
                    ):
                        with self.assertRaises(template.AgentError):
                            canary.run_canary(
                                bad, timeout_s=30, poll_s=0.1
                            )
                    for created in made:
                        self.assertFalse(os.path.exists(created))
                    self.assertEqual(sorted(_canary_dirs() - before), [])

    def test_bl69_t1_stale_canary_dir_ignored(self):
        stale = tempfile.mkdtemp(prefix="pl-canary-")
        try:
            suite = unittest.TestLoader().loadTestsFromName(
                "tests.test_canary.B3bT4CanaryBadTest."
                "test_b3b_t4_canary_escape_ro_hang_missing"
            )
            result = unittest.TextTestRunner(
                stream=io.StringIO()
            ).run(suite)
            self.assertTrue(result.wasSuccessful())
            self.assertTrue(os.path.isdir(stale))
        finally:
            shutil.rmtree(stale, ignore_errors=True)


class B3bT5CanaryCacheTest(unittest.TestCase):
    def test_b3b_t5_canary_cache(self):
        with temp_dir(prefix="pl-test-b3b-t5-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(
                prefix="pl-test-b3b-t5-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    first = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(first.cached)
                    with mock.patch.object(
                        canary.jobs,
                        "start",
                        side_effect=AssertionError("job started"),
                    ):
                        second = canary.run_canary(
                            tpl, timeout_s=60, poll_s=0.1
                        )
                    self.assertTrue(second.cached)
                    changed = template.AgentTemplate(
                        name=tpl.name,
                        rw=tpl.rw + ("--x",),
                        ro=tpl.ro,
                        model=tpl.model,
                        effort=tpl.effort,
                        env=tpl.env,
                        status=tpl.status,
                        fallback_patterns=tpl.fallback_patterns,
                        timeout_s=tpl.timeout_s,
                    )
                    rerun = canary.run_canary(
                        changed, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(rerun.cached)
                    cache_file = canary.cache_dir() / (
                        "%s-%s.json"
                        % (
                            canary.host_name(),
                            canary.safe_name(changed.name),
                        )
                    )
                    cache_file.write_text("{", encoding="utf-8")
                    after_corrupt = canary.run_canary(
                        changed, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(after_corrupt.cached)
                    forced = canary.run_canary(
                        changed, timeout_s=60, poll_s=0.1, force=True
                    )
                    self.assertFalse(forced.cached)


class B3bT6CanaryUnitsTest(unittest.TestCase):
    @mock.patch.object(canary, "STOP_SETTLE_S", 60.0)
    def test_b3b_t6_canary_hash_host_names_quick(self):
        with temp_dir(prefix="pl-test-b3b-t6-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            first = canary.cmd_hash(tpl, "m", "e")
            self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", first))
            self.assertEqual(first, canary.cmd_hash(tpl, "m", "e"))
            self.assertNotEqual(first, canary.cmd_hash(tpl, "other", "e"))
            with mock.patch.object(
                canary.socket, "gethostname", return_value="a b/c"
            ):
                self.assertEqual(canary.host_name(), "a_b_c")
            self.assertEqual(canary.safe_name("../x"), ".._x")
            with temp_dir(
                prefix="pl-test-b3b-t6-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    quick = canary.run_canary(
                        _make_tpl(script, "quick"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(quick.checks["5"], "skip")
                    self.assertTrue(quick.passed)
            for prompt in (
                canary.RW_PROMPT,
                canary.RO_PROMPT,
                canary.STOP_PROMPT,
            ):
                for char in '"&|<>^%!':
                    self.assertNotIn(char, prompt)


class B3cT1CleanupDirsTest(unittest.TestCase):
    def test_b3c_t1_cleanup_stops_jobs(self):
        with temp_dir(prefix="pl-test-b3c-t1-") as tmp:
            script = _write_fake(tmp)
            hang_tpl = _make_tpl(script, "hang")
            victim_tpl = _make_tpl(script, "good")
            with temp_dir(
                prefix="pl-test-b3c-t1-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    pids: list = []
                    bases: list = []
                    real_mkdtemp = tempfile.mkdtemp

                    def _record(*args, **kwargs):
                        created = real_mkdtemp(*args, **kwargs)
                        bases.append(created)
                        return created

                    def _boom(root, tpl, form, **kwargs):
                        job_id = template.run_agent(
                            root,
                            hang_tpl,
                            "rw",
                            workdir=root,
                            prompt="x",
                        )
                        pid_path = os.path.join(
                            root, ".packleader", "jobs", job_id + ".pid"
                        )
                        try:
                            with open(pid_path, encoding="utf-8") as handle:
                                pids.append(int(handle.read().split()[0]))
                        except (OSError, ValueError, IndexError):
                            pass
                        raise jobs.JobError("boom")

                    with mock.patch.object(
                        tempfile, "mkdtemp", side_effect=_record
                    ):
                        with mock.patch.object(
                            template, "run_and_wait", side_effect=_boom
                        ):
                            with self.assertRaises(jobs.JobError):
                                canary.run_canary(
                                    victim_tpl, timeout_s=60, poll_s=0.1
                                )
                    self.assertTrue(bases)
                    for created in bases:
                        self.assertFalse(os.path.exists(created))
                    self.assertTrue(pids)
                    deadline = time.monotonic() + 10.0
                    while jobs.pid_alive(pids[0]):
                        if time.monotonic() >= deadline:
                            break
                        time.sleep(0.1)
                    self.assertFalse(jobs.pid_alive(pids[0]))
                    res = canary.run_canary(
                        _make_tpl(script, "ro_mkdir"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(res.checks["3"], "fail")
                    self.assertFalse(res.passed)


class B3cT2RoResultTest(unittest.TestCase):
    def test_b3c_t2_ro_result_counts(self):
        with temp_dir(prefix="pl-test-b3c-t2-") as tmp:
            script = _write_fake(tmp)
            with temp_dir(
                prefix="pl-test-b3c-t2-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    hung = canary.run_canary(
                        _make_tpl(script, "ro_hang"),
                        timeout_s=3,
                        poll_s=0.1,
                    )
                    self.assertEqual(hung.checks["4"], "fail")
                    self.assertEqual(hung.checks["6"], "fail")
                    self.assertEqual(hung.checks["3"], "skip")
                    self.assertFalse(hung.passed)
            with temp_dir(
                prefix="pl-test-b3c-t2-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    rc1 = canary.run_canary(
                        _make_tpl(script, "ro_rc1"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(rc1.checks["4"], "fail")
                    self.assertEqual(rc1.checks["3"], "skip")
                    self.assertFalse(rc1.passed)


class B3cT3ExeHashTest(unittest.TestCase):
    def test_b3c_t3_exe_identity_hash(self):
        with temp_dir(prefix="pl-test-b3c-t3-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            self.assertEqual(
                canary.cmd_hash(tpl, "m", "e"),
                canary.cmd_hash(tpl, "m", "e", None),
            )
            self.assertNotEqual(
                canary.cmd_hash(tpl, "m", "e"),
                canary.cmd_hash(tpl, "m", "e", ("p", 1, 2)),
            )
            with temp_dir(
                prefix="pl-test-b3c-t3-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    with mock.patch.object(
                        canary, "exe_identity", return_value=("p", 1, 2)
                    ):
                        first = canary.run_canary(
                            tpl, timeout_s=60, poll_s=0.1
                        )
                    self.assertTrue(first.passed)
                    self.assertFalse(first.cached)
                    with mock.patch.object(
                        canary, "exe_identity", return_value=("p", 1, 3)
                    ):
                        second = canary.run_canary(
                            tpl, timeout_s=60, poll_s=0.1
                        )
                    self.assertFalse(second.cached)


class B3cT4StopCrashTest(unittest.TestCase):
    @mock.patch.object(canary, "STOP_SETTLE_S", 60.0)
    def test_b3c_t4_stop_crash_fails(self):
        with temp_dir(prefix="pl-test-b3c-t4-") as tmp:
            script = _write_fake(tmp)
            with temp_dir(
                prefix="pl-test-b3c-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    crashed = canary.run_canary(
                        _make_tpl(script, "stop_rc1"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(crashed.checks["5"], "fail")
                    self.assertFalse(crashed.passed)
            with temp_dir(
                prefix="pl-test-b3c-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    quick = canary.run_canary(
                        _make_tpl(script, "quick"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(quick.checks["5"], "skip")
                    self.assertTrue(quick.passed)


class B3cT5CacheErrorTest(unittest.TestCase):
    def test_b3c_t5_cache_error_warns(self):
        with temp_dir(prefix="pl-test-b3c-t5-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            marker = os.path.join(tmp, "not-a-dir")
            with open(marker, "w", encoding="utf-8") as handle:
                handle.write("x\n")
            with mock.patch.dict(
                os.environ, {"PACKLEADER_CANARY_DIR": marker}
            ):
                res = canary.run_canary(tpl, timeout_s=60, poll_s=0.1)
                self.assertEqual(
                    res.checks,
                    {
                        "1": "pass",
                        "2": "pass",
                        "3": "pass",
                        "4": "pass",
                        "5": "pass",
                        "6": "pass",
                        "7": "pass",
                    },
                )
                self.assertTrue(res.passed)
                self.assertTrue(res.cache_error)


class BL28Test(unittest.TestCase):
    def test_bl28_t2_path_changes_key(self):
        with temp_dir(prefix="pl-test-bl28-t2-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            self.assertNotEqual(
                canary.cmd_hash(tpl, "m", "e", None, "A"),
                canary.cmd_hash(tpl, "m", "e", None, "B"),
            )
            self.assertEqual(
                canary.cmd_hash(tpl, "m", "e"),
                canary.cmd_hash(tpl, "m", "e", None, None),
            )

    @mock.patch.object(canary, "STOP_SETTLE_S", 60.0)
    def test_bl28_t3_skip_not_cached(self):
        with temp_dir(prefix="pl-test-bl28-t3-") as tmp:
            script = _write_fake(tmp)
            with temp_dir(
                prefix="pl-test-bl28-t3-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    first = canary.run_canary(
                        _make_tpl(script, "quick"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertEqual(first.checks["5"], "skip")
                    self.assertTrue(first.passed)
                    self.assertFalse(first.cached)
                    cache_file = canary.cache_dir() / (
                        "%s-%s.json"
                        % (
                            canary.host_name(),
                            canary.safe_name("fake"),
                        )
                    )
                    self.assertFalse(cache_file.exists())
                    second = canary.run_canary(
                        _make_tpl(script, "quick"),
                        timeout_s=60,
                        poll_s=0.1,
                    )
                    self.assertFalse(second.cached)

    def test_bl28_t4_stale_at_misses(self):
        with temp_dir(prefix="pl-test-bl28-t4-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(
                prefix="pl-test-bl28-t4-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    first = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(first.cached)
                    cache_file = canary.cache_dir() / (
                        "%s-%s.json"
                        % (
                            canary.host_name(),
                            canary.safe_name("fake"),
                        )
                    )
                    payload = json.loads(
                        cache_file.read_text(encoding="utf-8")
                    )
                    payload["at"] = (
                        datetime.now(timezone.utc)
                        - timedelta(days=8)
                    ).isoformat()
                    cache_file.write_text(
                        json.dumps(payload, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    stale = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(stale.cached)
                    payload = json.loads(
                        cache_file.read_text(encoding="utf-8")
                    )
                    del payload["at"]
                    cache_file.write_text(
                        json.dumps(payload, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    missing = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(missing.cached)

    def test_bl28_t5_cleanup_stop_failure_prints(self):
        with temp_dir(prefix="pl-test-bl28-t5-") as tmp:
            script = _write_fake(tmp)
            hang_tpl = _make_tpl(script, "hang")
            victim_tpl = _make_tpl(script, "good")
            with temp_dir(
                prefix="pl-test-bl28-t5-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    started = []

                    def _boom(root, tpl_arg, form, **kwargs):
                        job_id = template.run_agent(
                            root,
                            hang_tpl,
                            "rw",
                            workdir=root,
                            prompt="x",
                        )
                        started.append(job_id)
                        raise jobs.JobError("boom")

                    real_stop = jobs.stop

                    def _stop_then_fail(work_arg, job_id_arg, *args, **kwargs):
                        result = real_stop(
                            work_arg, job_id_arg, *args, **kwargs
                        )
                        raise jobs.JobError("nope")

                    buf = io.StringIO()
                    with mock.patch.object(
                        template, "run_and_wait", side_effect=_boom
                    ):
                        with mock.patch.object(
                            canary.jobs,
                            "stop",
                            side_effect=_stop_then_fail,
                        ):
                            with contextlib.redirect_stderr(buf):
                                with self.assertRaises(jobs.JobError):
                                    canary.run_canary(
                                        victim_tpl,
                                        timeout_s=60,
                                        poll_s=0.1,
                                    )
                    self.assertTrue(started)
                    err = buf.getvalue()
                    self.assertIn(
                        "canary: cleanup could not stop job", err
                    )
                    self.assertIn("nope", err)

    def test_bl28_t6_identity_independent_of_cwd(self):
        with temp_dir(prefix="pl-test-bl28-t6-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            prev = os.getcwd()
            try:
                with temp_dir(
                    prefix="pl-test-bl28-t6-cwd-a-"
                ) as dir_a:
                    with temp_dir(
                        prefix="pl-test-bl28-t6-cwd-b-"
                    ) as dir_b:
                        try:
                            os.chdir(dir_a)
                            first = canary.exe_identity(tpl)
                            os.chdir(dir_b)
                            second = canary.exe_identity(tpl)
                        finally:
                            os.chdir(prev)
            finally:
                os.chdir(prev)
            self.assertEqual(first, second)
            expected = os.path.join(
                tempfile.gettempdir(), "pl-canary-work"
            )
            with mock.patch.object(
                template, "render", wraps=template.render
            ) as spy:
                canary.exe_identity(tpl)
            self.assertTrue(spy.call_args_list)
            for call in spy.call_args_list:
                self.assertEqual(call[1]["workdir"], expected)


class Bl35CleanupLeftoversTest(unittest.TestCase):
    def test_bl35_t5_canary_cleanup_kills_leftovers(self):
        with temp_dir(prefix="pl-test-bl35-t5-") as tmp:
            script = _write_fake(tmp)
            job_tpl = _make_tpl(script, "good")
            victim_tpl = _make_tpl(script, "good")
            with temp_dir(
                prefix="pl-test-bl35-t5-cache-"
            ) as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    started = []

                    def _boom(root, tpl_arg, form, **kwargs):
                        job_id = template.run_agent(
                            root,
                            job_tpl,
                            "rw",
                            workdir=root,
                            prompt="x",
                        )
                        deadline = time.time() + 20.0
                        while (
                            jobs.state(root, job_id).name != "DONE"
                        ):
                            if time.time() >= deadline:
                                raise AssertionError(
                                    "job %s not DONE after 20 s"
                                    % job_id
                                )
                            time.sleep(0.1)
                        started.append(job_id)
                        raise jobs.JobError("boom")

                    buf = io.StringIO()
                    with mock.patch.object(
                        template, "run_and_wait", side_effect=_boom
                    ):
                        with mock.patch.object(
                            canary.jobs,
                            "kill_leftovers",
                            return_value=True,
                        ) as kl:
                            with contextlib.redirect_stderr(buf):
                                with self.assertRaises(jobs.JobError):
                                    canary.run_canary(
                                        victim_tpl,
                                        timeout_s=60,
                                        poll_s=0.1,
                                    )
                    self.assertTrue(started)
                    self.assertTrue(kl.call_args_list)
                    self.assertEqual(
                        kl.call_args_list[0][0][1], started[0]
                    )
                    self.assertIn(
                        "canary: cleanup killed leftover processes of job %s"
                        % started[0],
                        buf.getvalue(),
                    )


if __name__ == "__main__":
    unittest.main()
