"""The nag model decision log names the session and the cause of an error (BL-193)."""

import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from packleader import nag_model
from tests.support import temp_dir
from tests.test_bl115 import _env
from tests.test_bl148c import _stop
from tests.test_bl149a import _fake_urlopen, _pack_gemini
from tests.test_nag import _block_payload


def _http_error(code):
    return urllib.error.HTTPError(
        nag_model.URL, code, "quota of test-key used up", {}, io.BytesIO(b"")
    )


def _failing(exc):
    return mock.patch.object(
        nag_model.urllib.request, "urlopen", mock.MagicMock(side_effect=exc)
    )


def _answering(value):
    return mock.patch.object(
        nag_model.urllib.request,
        "urlopen",
        _fake_urlopen({"answers": {"self_ask": {"noul": value}}}),
    )


class T1CauseTest(unittest.TestCase):
    def test_bl193_t1_cause_of_an_error(self):
        cases = [
            (_http_error(429), "error", "HTTP 429"),
            (_http_error(503), "error", "HTTP 503"),
            (urllib.error.URLError(ConnectionResetError("reset")), "error", "ConnectionResetError"),
            (urllib.error.URLError("unknown url type"), "error", "URLError"),
            (OSError("down"), "error", "OSError"),
            (TimeoutError(), "timeout", None),
            (urllib.error.URLError(TimeoutError()), "timeout", None),
        ]
        with temp_dir(prefix="pl-test-bl193-t1-") as tmp:
            _pack_gemini(tmp)
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                for exc, reason, cause in cases:
                    with self.subTest(exc=repr(exc)):
                        detail: dict = {}
                        with _failing(exc):
                            result = nag_model.ask("A or B.", tmp, detail=detail)
                        self.assertIsNone(result)
                        self.assertEqual(detail["reason"], reason)
                        self.assertEqual(detail["cause"], cause)
                detail = {}
                with _answering(0.8):
                    self.assertEqual(nag_model.ask("A or B.", tmp, detail=detail), 0.8)
                self.assertIsNone(detail["cause"])
                detail = {}
                with mock.patch.object(
                    nag_model.config, "load", side_effect=ValueError("bad file")
                ):
                    self.assertIsNone(nag_model.ask("A or B.", tmp, detail=detail))
                self.assertEqual(detail, {"reason": "error", "ms": None, "cause": "ValueError"})


class T2RowTest(unittest.TestCase):
    def test_bl193_t2_row_names_session_and_cause(self):
        message = "Fixed.\n\nWhich option do you want?"
        with temp_dir(prefix="pl-test-bl193-t2-") as tmp:
            with temp_dir(prefix="pl-test-bl193-t2home-") as htmp:
                _pack_gemini(tmp)
                log_path = os.path.join(htmp, ".packleader", "nag", "decisions.jsonl")
                with _env(GEMINI_API_KEY="test-key"):
                    with _failing(_http_error(429)):
                        _block_payload(_stop(tmp, htmp, message, session_id="s-one"))
                    with _answering(0.9):
                        _block_payload(_stop(tmp, htmp, message, session_id="s-two"))
                    with _answering(0.1):
                        _stop(tmp, htmp, message, session_id="s-three")
                    for unsafe in ("../x", "", None, 7, "a" * 101):
                        with _answering(0.1):
                            _stop(tmp, htmp, message, session_id=unsafe)
                with open(log_path, encoding="utf-8") as handle:
                    raw = handle.read()
                rows = [json.loads(line) for line in raw.splitlines()]
                self.assertEqual(
                    [(row["session"], row["reason"], row["cause"]) for row in rows],
                    [
                        ("s-one", "error", "HTTP 429"),
                        ("s-two", "answer", None),
                        ("s-three", "answer", None),
                    ]
                    + [(None, "answer", None)] * 5,
                )
                for hidden in ("test-key", "googleapis", "Which option"):
                    self.assertNotIn(hidden, raw)


if __name__ == "__main__":
    unittest.main()
