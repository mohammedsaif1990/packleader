"""Whole-call web timeout tests for BL-164."""

import os
import threading
import time
import unittest
from unittest import mock

from packleader import nag_model, net, upgrade
from tests.support import temp_dir
from tests.test_bl149a import _pack_gemini


def _stuck(release):
    """A fake urlopen/read that blocks until `release` is set, then fails."""

    def fake(*args, **kwargs):
        release.wait(6)
        raise OSError("late")

    return fake


def _body_context(body):
    raw = body() if callable(body) else body
    text = mock.MagicMock()
    text.read.return_value = raw
    context = mock.MagicMock()
    context.__enter__.return_value = text
    context.__exit__.return_value = False
    return mock.MagicMock(return_value=context)


class T1ReadUrlTest(unittest.TestCase):
    def test_bl164_t1_stuck_urlopen_times_out(self):
        release = threading.Event()
        with mock.patch("urllib.request.urlopen", _stuck(release)):
            start = time.monotonic()
            try:
                with self.assertRaises(TimeoutError):
                    net.read_url("http://pl.invalid/", 0.2)
                elapsed = time.monotonic() - start
            finally:
                release.set()
        self.assertLess(elapsed, 4)

    def test_bl164_t1_stuck_read_times_out(self):
        release = threading.Event()
        text = mock.MagicMock()
        text.read.side_effect = _stuck(release)
        context = mock.MagicMock()
        context.__enter__.return_value = text
        context.__exit__.return_value = False
        with mock.patch(
            "urllib.request.urlopen", mock.MagicMock(return_value=context)
        ):
            start = time.monotonic()
            try:
                with self.assertRaises(TimeoutError):
                    net.read_url("http://pl.invalid/", 0.2)
                elapsed = time.monotonic() - start
            finally:
                release.set()
        self.assertLess(elapsed, 4)

    def test_bl164_t1_body_returned_once(self):
        with mock.patch(
            "urllib.request.urlopen", _body_context(b"ok")
        ) as fake:
            self.assertEqual(net.read_url("http://pl.invalid/", 0.2), b"ok")
            self.assertEqual(fake.call_count, 1)
            call = fake.call_args
            self.assertEqual(call.args[0], "http://pl.invalid/")
            self.assertEqual(call.kwargs["timeout"], 0.2)
        with mock.patch(
            "urllib.request.urlopen", _body_context(b"")
        ):
            self.assertEqual(net.read_url("http://pl.invalid/", 0.2), b"")

    def test_bl164_t1_error_reraised(self):
        err = OSError("down")
        with mock.patch(
            "urllib.request.urlopen", mock.MagicMock(side_effect=err)
        ):
            with self.assertRaises(OSError) as caught:
                net.read_url("http://pl.invalid/", 0.2)
        self.assertIs(caught.exception, err)


class T2AskTest(unittest.TestCase):
    def test_bl164_t2_ask_timeout(self):
        release = threading.Event()
        with temp_dir(prefix="pl-test-bl164-t2-") as tmp:
            _pack_gemini(tmp)
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                with mock.patch.object(nag_model, "TIMEOUT_S", 0.2):
                    with mock.patch(
                        "urllib.request.urlopen", _stuck(release)
                    ):
                        d = {}
                        start = time.monotonic()
                        try:
                            result = nag_model.ask(
                                "I can take A or B.", tmp, detail=d
                            )
                            elapsed = time.monotonic() - start
                        finally:
                            release.set()
        self.assertIsNone(result)
        self.assertEqual(d["reason"], "timeout")
        self.assertLess(elapsed, 4)
        self.assertLess(d["ms"], 4000)


class T3UpgradeTest(unittest.TestCase):
    def test_bl164_t3_latest_timeout(self):
        release = threading.Event()
        with mock.patch("urllib.request.urlopen", _stuck(release)):
            start = time.monotonic()
            try:
                with self.assertRaises(upgrade.UpgradeError):
                    upgrade.latest("packleader", timeout=0.2)
                elapsed = time.monotonic() - start
            finally:
                release.set()
        self.assertLess(elapsed, 4)

    def test_bl164_t3_in_index_timeout_arg(self):
        with mock.patch(
            "urllib.request.urlopen",
            mock.MagicMock(side_effect=AssertionError("must not run")),
        ):
            with mock.patch.object(
                upgrade.net,
                "read_url",
                mock.MagicMock(side_effect=TimeoutError("no answer")),
            ) as fake:
                with self.assertRaises(upgrade.UpgradeError):
                    upgrade.in_index("packleader", "0.0.9")
        self.assertEqual(fake.call_args.args[1], 20)


if __name__ == "__main__":
    unittest.main()
