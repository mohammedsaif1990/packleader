"""Nag model decision log and trend summary tests for BL-163."""

import json
import os
import re
import unittest
import urllib.error
from datetime import date
from unittest import mock

from packleader import health, nag_model
from tests.support import temp_dir
from tests.test_bl115 import _env
from tests.test_bl148c import MINIMAL_TOML, _stop
from tests.test_bl149a import _fake_urlopen, _pack_gemini, _pack_text
from tests.test_nag import _block_payload, _nag_env


class T1AskDetailTest(unittest.TestCase):
    def test_bl163_t1_ask_detail(self):
        with temp_dir(prefix="pl-test-bl163-t1-") as tmp:
            _pack_gemini(tmp)
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                d: dict = {}
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    _fake_urlopen({"answers": {"self_ask": {"noul": 0.8}}}),
                ):
                    result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertEqual(result, 0.8)
                self.assertEqual(d["reason"], "answer")
                self.assertIsInstance(d["ms"], int)
                self.assertGreaterEqual(d["ms"], 0)

                d = {}
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    mock.MagicMock(side_effect=TimeoutError()),
                ):
                    result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "timeout")
                self.assertIsInstance(d["ms"], int)

                d = {}
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    mock.MagicMock(
                        side_effect=urllib.error.URLError(TimeoutError())
                    ),
                ):
                    result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "timeout")

                d = {}
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    mock.MagicMock(side_effect=OSError("down")),
                ):
                    result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "error")
                self.assertIsInstance(d["ms"], int)

                d = {}
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    _fake_urlopen({"answers": {"self_ask": {"noul": 2}}}),
                ):
                    result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "bad_answer")
                self.assertIsInstance(d["ms"], int)

                d = {}
                result = nag_model.ask("   ", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "no_text")
                self.assertIsNone(d["ms"])

            with mock.patch.dict(os.environ):
                os.environ.pop("GEMINI_API_KEY", None)
                d = {}
                result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "no_key")
                self.assertIsNone(d["ms"])

            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                _pack_text(
                    tmp,
                    MINIMAL_TOML
                    + '\n[nag]\nmodel = "gemini"\nscrub_file = "nope.txt"\n',
                )
                d = {}
                result = nag_model.ask("I can take A or B.", tmp, detail=d)
                self.assertIsNone(result)
                self.assertEqual(d["reason"], "scrub_file")
                self.assertIsNone(d["ms"])


class T2LogDecisionTest(unittest.TestCase):
    def test_bl163_t2_log_decision(self):
        with temp_dir(prefix="pl-test-bl163-t2home-") as home:
            target = os.path.join(home, ".packleader", "nag", "decisions.jsonl")
            nag_model.log_decision(home, {"a": 1})
            nag_model.log_decision(home, {"a": 2})
            with open(target, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0]), {"a": 1})
            self.assertEqual(json.loads(lines[1]), {"a": 2})
            with mock.patch.object(nag_model, "LOG_MAX_BYTES", 5):
                nag_model.log_decision(home, {"a": 3})
            rotated = os.path.join(home, ".packleader", "nag", "decisions.jsonl.1")
            with open(rotated, encoding="utf-8") as handle:
                old_lines = handle.read().splitlines()
            self.assertEqual(len(old_lines), 2)
            self.assertEqual(json.loads(old_lines[0]), {"a": 1})
            self.assertEqual(json.loads(old_lines[1]), {"a": 2})
            with open(target, encoding="utf-8") as handle:
                new_lines = handle.read().splitlines()
            self.assertEqual(len(new_lines), 1)
            self.assertEqual(json.loads(new_lines[0]), {"a": 3})

    def test_bl163_t2_log_decision_home_is_file(self):
        with temp_dir(prefix="pl-test-bl163-t2file-") as tmp:
            path = os.path.join(tmp, "home-file")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("x")
            self.assertIsNone(nag_model.log_decision(path, {"a": 1}))


class T3RunBlockLogTest(unittest.TestCase):
    def test_bl163_t3_run_block_logs(self):
        message = "Fixed.\n\nWhich option do you want?"
        with temp_dir(prefix="pl-test-bl163-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl163-t3home-") as htmp:
                _pack_gemini(tmp)
                log_path = os.path.join(
                    htmp, ".packleader", "nag", "decisions.jsonl"
                )

                def _rows():
                    with open(log_path, encoding="utf-8") as handle:
                        return [
                            json.loads(line)
                            for line in handle.read().splitlines()
                        ]

                with _env(GEMINI_API_KEY="test-key"):
                    with mock.patch.object(
                        nag_model.urllib.request,
                        "urlopen",
                        _fake_urlopen(
                            {"answers": {"self_ask": {"noul": 0.9}}}
                        ),
                    ):
                        out = _stop(tmp, htmp, message)
                _block_payload(out)
                rows = _rows()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["reason"], "answer")
                self.assertEqual(rows[0]["p"], 0.9)
                self.assertIsInstance(rows[0]["ms"], int)
                self.assertIs(rows[0]["sent_back"], True)
                self.assertEqual(
                    rows[0]["root"],
                    os.path.normcase(os.path.abspath(tmp)),
                )
                self.assertTrue(
                    re.match(
                        r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$",
                        rows[0]["at"],
                    )
                )
                with open(log_path, encoding="utf-8") as handle:
                    self.assertNotIn("Which option", handle.read())

                with _env():
                    out = _stop(tmp, htmp, message)
                _block_payload(out)
                rows = _rows()
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[1]["reason"], "no_key")
                self.assertIsNone(rows[1]["p"])
                self.assertIsNone(rows[1]["ms"])
                self.assertIs(rows[1]["sent_back"], True)

                with _env(GEMINI_API_KEY="test-key"):
                    with mock.patch.object(
                        nag_model.urllib.request,
                        "urlopen",
                        _fake_urlopen(
                            {"answers": {"self_ask": {"noul": 0.1}}}
                        ),
                    ):
                        out = _stop(tmp, htmp, message)
                self.assertEqual(out, "")
                rows = _rows()
                self.assertEqual(len(rows), 3)
                self.assertIs(rows[2]["sent_back"], False)

                with _env(GEMINI_API_KEY="test-key"):
                    with mock.patch.object(
                        nag_model, "ask", return_value=0.1
                    ):
                        out = _stop(tmp, htmp, message)
                self.assertEqual(out, "")
                rows = _rows()
                self.assertEqual(len(rows), 4)
                self.assertEqual(rows[3]["reason"], "unknown")

                _pack_text(tmp, MINIMAL_TOML)
                with _env():
                    _stop(tmp, htmp, message)
                self.assertEqual(len(_rows()), 4)


def _write_decisions(home, lines):
    target = os.path.join(home, ".packleader", "nag", "decisions.jsonl")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            if isinstance(line, str):
                handle.write(line + "\n")
            else:
                handle.write(json.dumps(line) + "\n")


class T4TrendSummaryTest(unittest.TestCase):
    def test_bl163_t4_trend_summary(self):
        today = date(2026, 12, 21)
        with temp_dir(prefix="pl-test-bl163-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl163-t4home-") as home:
                with _nag_env():
                    _pack_gemini(tmp)
                    root = os.path.normcase(os.path.abspath(tmp))
                    other = os.path.normcase(os.path.abspath(tmp + "-other"))
                    _write_decisions(
                        home,
                        [
                            {
                                "at": "2026-12-21T10:00:00Z",
                                "root": root,
                                "p": 0.9,
                                "reason": "answer",
                                "ms": 100,
                                "sent_back": True,
                            },
                            {
                                "at": "2026-12-21T11:00:00Z",
                                "root": root,
                                "p": 0.1,
                                "reason": "answer",
                                "ms": 300,
                                "sent_back": False,
                            },
                            {
                                "at": "2026-12-21T12:00:00Z",
                                "root": root,
                                "p": None,
                                "reason": "no_key",
                                "ms": None,
                                "sent_back": False,
                            },
                            {
                                "at": "2026-12-21T13:00:00Z",
                                "root": other,
                                "p": None,
                                "reason": "timeout",
                                "ms": 3000,
                                "sent_back": False,
                            },
                            {
                                "at": "2026-12-10T10:00:00Z",
                                "root": root,
                                "p": 0.9,
                                "reason": "answer",
                                "ms": 50,
                                "sent_back": True,
                            },
                            "not json",
                        ],
                    )
                    data = health.collect(
                        tmp, home=home, days=3, today=today, trend=True
                    )
                    self.assertEqual(
                        data["nag_model"],
                        {
                            "calls": 3,
                            "answered": 2,
                            "sent_back": 1,
                            "fallbacks": {"no_key": 1},
                            "p50_ms": 100,
                            "p95_ms": 300,
                        },
                    )
                    self.assertIn(
                        "Nag model (last 3 days): 3 calls, "
                        "2 answered by gemini-decision-2, 1 sent back; "
                        "fallbacks: no_key 1; latency p50 100 ms, p95 300 ms",
                        health.render(data),
                    )


class T5TrendEmptyTest(unittest.TestCase):
    def test_bl163_t5_trend_empty(self):
        today = date(2026, 12, 21)
        with temp_dir(prefix="pl-test-bl163-t5-") as tmp:
            with temp_dir(prefix="pl-test-bl163-t5home-") as home:
                with _nag_env():
                    _pack_gemini(tmp)
                    data = health.collect(
                        tmp, home=home, days=3, today=today, trend=True
                    )
                    self.assertEqual(
                        data["nag_model"],
                        {
                            "calls": 0,
                            "answered": 0,
                            "sent_back": 0,
                            "fallbacks": {},
                            "p50_ms": None,
                            "p95_ms": None,
                        },
                    )
                    self.assertIn(
                        "Nag model (last 3 days): no decisions logged",
                        health.render(data),
                    )
                    _pack_text(tmp, MINIMAL_TOML)
                    data = health.collect(
                        tmp, home=home, days=3, today=today, trend=True
                    )
                    self.assertIsNone(data["nag_model"])
                    self.assertNotIn("Nag model", health.render(data))
                    data = health.collect(
                        tmp, home=home, days=3, today=today, trend=False
                    )
                    self.assertNotIn("nag_model", data)


if __name__ == "__main__":
    unittest.main()
