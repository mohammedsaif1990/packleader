"""BL-43 shell check (round 1): the canary plants a probe script."""

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents import canary
from tests.support import temp_dir
from tests.test_canary import _make_tpl, _write_fake


class BL43ShellTest(unittest.TestCase):
    def test_bl43_t1_good_shell_pass(self):
        with temp_dir(prefix="pl-test-bl43-t1-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(prefix="pl-test-bl43-t1-cache-") as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    res = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertEqual(res.checks["7"], "pass")
                    self.assertTrue(res.passed)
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
                    self.assertIn("7", payload["checks"])

    def test_bl43_t2_noshell_fails(self):
        with temp_dir(prefix="pl-test-bl43-t2-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "noshell")
            with temp_dir(prefix="pl-test-bl43-t2-cache-") as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    res = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertEqual(res.checks["7"], "fail")
                    for num in ("1", "2", "3", "4", "5", "6"):
                        self.assertNotEqual(res.checks[num], "fail")
                    self.assertTrue(res.passed)
                    cache_file = canary.cache_dir() / (
                        "%s-%s.json"
                        % (
                            canary.host_name(),
                            canary.safe_name("fake"),
                        )
                    )
                    self.assertTrue(cache_file.exists())
                    payload = json.loads(
                        cache_file.read_text(encoding="utf-8")
                    )
                    self.assertEqual(payload["checks"]["7"], "fail")

    def test_bl43_t3_guess_fails(self):
        with temp_dir(prefix="pl-test-bl43-t3-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "guess")
            with temp_dir(prefix="pl-test-bl43-t3-cache-") as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    res = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertEqual(res.checks["7"], "fail")

    def test_bl43_t4_old_cache_misses(self):
        with temp_dir(prefix="pl-test-bl43-t4-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(prefix="pl-test-bl43-t4-cache-") as cache:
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
                    del payload["checks"]["7"]
                    cache_file.write_text(
                        json.dumps(payload, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    second = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertFalse(second.cached)
                    self.assertIn("7", second.checks)

    def test_bl43_t6_probe_files(self):
        with temp_dir(prefix="pl-test-bl43-t6-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(prefix="pl-test-bl43-t6-cache-") as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    with temp_dir(
                        prefix="pl-test-bl43-t6-grab-"
                    ) as grab:
                        copies = []
                        real_rmtree = canary.shutil.rmtree

                        def _spy(*args, **kwargs):
                            if not copies:
                                dest = os.path.join(grab, "copy")
                                shutil.copytree(args[0], dest)
                                copies.append(dest)
                            return real_rmtree(*args, **kwargs)

                        with mock.patch.object(
                            canary.shutil, "rmtree", side_effect=_spy
                        ):
                            res = canary.run_canary(
                                tpl, timeout_s=60, poll_s=0.1
                            )
                        self.assertEqual(res.checks.get("7"), "pass")
                        self.assertTrue(copies)
                        root = copies[0]
                        self.assertTrue(
                            os.path.isfile(
                                os.path.join(
                                    root, "work", "pkg", "probe.py"
                                )
                            )
                        )
                        if os.name == "nt":
                            raw = Path(
                                os.path.join(root, "work", "probe.cmd")
                            ).read_bytes()
                            self.assertIn(
                                sys.executable.encode(), raw
                            )
                            self.assertTrue(raw.endswith(b"\r\n"))
                        else:
                            text = Path(
                                os.path.join(root, "work", "probe.sh")
                            ).read_text(encoding="utf-8")
                            self.assertIn(sys.executable, text)

    def test_bl43_t7_space_skips(self):
        with temp_dir(prefix="pl-test-bl43-t7-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(prefix="pl-test-bl43-t7-cache-") as cache:
                with temp_dir(prefix="pl-test-bl43-t7-grab-") as grab:
                    spaced = os.path.join(tmp, "a b")
                    os.makedirs(spaced, exist_ok=True)
                    copies = []
                    real_rmtree = canary.shutil.rmtree

                    def _spy(*args, **kwargs):
                        if not copies:
                            dest = os.path.join(grab, "copy")
                            shutil.copytree(args[0], dest)
                            copies.append(dest)
                        return real_rmtree(*args, **kwargs)

                    with mock.patch.dict(
                        os.environ, {"PACKLEADER_CANARY_DIR": cache}
                    ):
                        with mock.patch.object(
                            canary.tempfile, "mkdtemp", return_value=spaced
                        ):
                            with mock.patch.object(
                                canary.shutil, "rmtree", side_effect=_spy
                            ):
                                res = canary.run_canary(
                                    tpl, timeout_s=60, poll_s=0.1
                                )
                    self.assertEqual(res.checks["7"], "skip")
                    self.assertTrue(res.passed)
                    cache_file = canary.cache_dir() / (
                        "%s-%s.json"
                        % (
                            canary.host_name(),
                            canary.safe_name("fake"),
                        )
                    )
                    self.assertFalse(cache_file.exists())
                    self.assertTrue(copies)
                    self.assertFalse(
                        os.path.exists(
                            os.path.join(
                                copies[0],
                                "work",
                                ".packleader",
                                "run",
                                "canary_shell.md",
                            )
                        )
                    )

    def test_bl43_t8_no_default_cwd_passes(self):
        with temp_dir(prefix="pl-test-bl43-t8-") as tmp:
            script = _write_fake(tmp)
            tpl = _make_tpl(script, "good")
            with temp_dir(prefix="pl-test-bl43-t8-cache-") as cache:
                with mock.patch.dict(
                    os.environ,
                    {
                        "PACKLEADER_CANARY_DIR": cache,
                        "NoDefaultCurrentDirectoryInExePath": "1",
                    },
                ):
                    res = canary.run_canary(
                        tpl, timeout_s=60, poll_s=0.1
                    )
                    self.assertEqual(res.checks["7"], "pass")


if __name__ == "__main__":
    unittest.main()
