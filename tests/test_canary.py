"""Canary checks 1-6 (Do 3, tests T3-T6)."""

import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents import canary, template


FAKE_SCRIPT = '''\
import os
import re
import sys
import time

args = sys.argv[1:]
text = " ".join(args)
mode = os.environ.get("FAKE_MODE", "good")
is_ro = "--ro" in args

if "Read every file in this folder twice" in text:
    if mode == "quick":
        sys.exit(0)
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


class B3bT3CanaryGoodTest(unittest.TestCase):
    def test_b3b_t3_canary_good(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-b3b-t3-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with tempfile.TemporaryDirectory(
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
        with tempfile.TemporaryDirectory(prefix="pl-test-b3b-t4-") as tmp:
            script = _write_fake(tmp)
            with tempfile.TemporaryDirectory(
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
            with tempfile.TemporaryDirectory(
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
            with tempfile.TemporaryDirectory(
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
            with tempfile.TemporaryDirectory(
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

                    with mock.patch.object(
                        tempfile, "mkdtemp", side_effect=_record
                    ):
                        with self.assertRaises(template.AgentError):
                            canary.run_canary(
                                bad, timeout_s=30, poll_s=0.1
                            )
                    for created in made:
                        self.assertFalse(os.path.exists(created))
                    left = [
                        name
                        for name in os.listdir(tempfile.gettempdir())
                        if name.startswith("pl-canary-")
                    ]
                    self.assertEqual(left, [])


class B3bT5CanaryCacheTest(unittest.TestCase):
    def test_b3b_t5_canary_cache(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-b3b-t5-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with tempfile.TemporaryDirectory(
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
    def test_b3b_t6_canary_hash_host_names_quick(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-b3b-t6-") as tmp:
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
            with tempfile.TemporaryDirectory(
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


if __name__ == "__main__":
    unittest.main()
