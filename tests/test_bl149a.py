"""Stop hook nag-model route tests for BL-149a."""

import io
import json
import os
import unittest
from unittest import mock

from packleader import config, nag, nag_model, settings
from tests import test_nag
from tests.support import temp_dir
from tests.test_bl115 import _env
from tests.test_bl148c import MINIMAL_TOML, _write_pack, _stop
from tests.test_nag import _block_payload, _write


GEMINI_TOML = MINIMAL_TOML + '\n[nag]\nmodel = "gemini"\nscrub_file = "words.txt"\n'


def _fake_urlopen(payload):
    raw = json.dumps(payload).encode("utf-8")
    body = mock.MagicMock()
    body.read.return_value = raw
    context = mock.MagicMock()
    context.__enter__.return_value = body
    return mock.MagicMock(return_value=context)


def _pack_gemini(tmp):
    _write_pack(tmp, GEMINI_TOML)
    _write(os.path.join(tmp, "words.txt"), "secretproj\n")


def _pack_text(tmp, text):
    _write(os.path.join(tmp, ".packleader", "product.toml"), text)


class T1ScrubTest(unittest.TestCase):
    def test_bl149a_t1_scrub_and_read_words(self):
        self.assertEqual(
            nag_model.scrub(
                "mail a.b@x.org about Acme-Prod and acme",
                ["acme", "Acme-Prod"],
            ),
            "mail [email] about [x] and [x]",
        )
        self.assertEqual(nag_model.scrub("plain", []), "plain")
        with temp_dir(prefix="pl-test-bl149a-t1-") as tmp:
            path = os.path.join(tmp, "words.txt")
            _write(path, "# c\n\nfoo\n bar \n")
            self.assertEqual(nag_model.read_words(path), ["foo", "bar"])
            self.assertIsNone(
                nag_model.read_words(os.path.join(tmp, "missing.txt"))
            )


class T2AskTest(unittest.TestCase):
    def test_bl149a_t2_ask_sends_scrubbed_tail(self):
        with temp_dir(prefix="pl-test-bl149a-t2-") as tmp:
            _pack_gemini(tmp)
            fake = _fake_urlopen(
                {"answers": {"self_ask": {"noul": 0.83, "confidence": 0.83}}}
            )
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                with mock.patch.object(
                    nag_model.urllib.request, "urlopen", fake
                ):
                    result = nag_model.ask(
                        "x" * 3000 + " about secretproj", tmp
                    )
            self.assertEqual(result, 0.83)
            self.assertEqual(fake.call_count, 1)
            call = fake.call_args
            request = call.args[0]
            self.assertEqual(request.full_url, nag_model.URL)
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(
                request.get_header("X-goog-api-key"), "test-key"
            )
            self.assertNotIn("test-key", request.full_url)
            self.assertEqual(call.kwargs["timeout"], 3)
            body = json.loads(request.data)
            self.assertEqual(body["model"], "gemini-decision-2")
            self.assertLessEqual(len(body["input"]), 2000)
            self.assertTrue(body["input"].endswith(" about [x]"))
            self.assertEqual(list(body["questions"]), ["self_ask", "work_left_1", "work_left_2", "work_left_3"])
            self.assertEqual(
                body["questions"]["self_ask"]["type"], "noul"
            )
            self.assertEqual(
                body["questions"]["self_ask"]["instructions"],
                nag_model.QUESTION,
            )

    def test_bl149a_t2_straddle_and_question_for(self):
        with temp_dir(prefix="pl-test-bl149a-t2b-") as tmp:
            _pack_gemini(tmp)
            fake = _fake_urlopen(
                {"answers": {"self_ask": {"noul": 0.2, "confidence": 0.2}}}
            )
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                with mock.patch.object(
                    nag_model.urllib.request, "urlopen", fake
                ):
                    nag_model.ask("secretproj" + "y" * 1995, tmp)
            sent = json.loads(fake.call_args.args[0].data)["input"]
            self.assertNotIn("retproj", sent)
            self.assertTrue(sent.startswith("[x]"))
            self.assertIn(
                "a merge is not owner-only",
                nag_model.question_for(tmp, True, False),
            )
            self.assertNotIn(
                "a push is not",
                nag_model.question_for(tmp, True, False),
            )
            _pack_text(
                tmp,
                GEMINI_TOML + '\n[policy]\nextra_stop_for = ["a vendor contract"]\n',
            )
            self.assertTrue(
                nag_model.question_for(tmp).endswith(
                    " Also owner-only: a vendor contract."
                )
            )


class T3NoAnswerTest(unittest.TestCase):
    def test_bl149a_t3_ask_none_cases(self):
        with temp_dir(prefix="pl-test-bl149a-t3-") as tmp:
            with mock.patch.dict(os.environ):
                os.environ.pop("GEMINI_API_KEY", None)
                os.environ.pop("PACKLEADER_NAG_MODEL", None)
                _pack_gemini(tmp)
                never = mock.MagicMock(
                    side_effect=AssertionError("urlopen called")
                )
                with mock.patch.object(
                    nag_model.urllib.request, "urlopen", never
                ):
                    self.assertIsNone(
                        nag_model.ask("I can take A or B.", tmp)
                    )
                    self.assertEqual(never.call_count, 0)
                    _pack_text(
                        tmp,
                        MINIMAL_TOML
                        + '\n[nag]\nmodel = "gemini"\nscrub_file = "nope.txt"\n',
                    )
                    os.environ["GEMINI_API_KEY"] = "test-key"
                    self.assertIsNone(
                        nag_model.ask("I can take A or B.", tmp)
                    )
                    self.assertEqual(never.call_count, 0)
                    _pack_text(tmp, GEMINI_TOML)
                    self.assertIsNone(nag_model.ask("   ", tmp))
                    self.assertEqual(never.call_count, 0)
                    os.environ["PACKLEADER_NAG_MODEL"] = "gemini"
                    _pack_text(
                        tmp, MINIMAL_TOML + '\n[nag]\nmodel = "x"\n'
                    )
                    self.assertIsNone(
                        nag_model.ask("I can take A or B.", tmp)
                    )
                    self.assertEqual(never.call_count, 0)
                    _pack_text(
                        tmp,
                        MINIMAL_TOML
                        + '\n[nag]\nmodel = "gemini"\nscrub_file = 5\n',
                    )
                    self.assertIsNone(
                        nag_model.ask("I can take A or B.", tmp)
                    )
                    self.assertEqual(never.call_count, 0)
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    mock.MagicMock(side_effect=TimeoutError),
                ):
                    _pack_text(tmp, GEMINI_TOML)
                    self.assertIsNone(
                        nag_model.ask("I can take A or B.", tmp)
                    )
                with mock.patch.object(
                    nag_model.urllib.request,
                    "urlopen",
                    mock.MagicMock(side_effect=OSError("down")),
                ):
                    self.assertIsNone(
                        nag_model.ask("I can take A or B.", tmp)
                    )
                for payload in (
                    {},
                    {"answers": {"self_ask": {"noul": "high"}}},
                    {"answers": {"self_ask": {"noul": 1.5}}},
                ):
                    with mock.patch.object(
                        nag_model.urllib.request,
                        "urlopen",
                        _fake_urlopen(payload),
                    ):
                        self.assertIsNone(
                            nag_model.ask("I can take A or B.", tmp)
                        )
                with mock.patch.object(
                    nag_model.urllib.request, "urlopen", never
                ):
                    with temp_dir(prefix="pl-test-bl149a-t3k-") as bare:
                        self.assertIsNone(
                            nag_model.ask("I can take A or B.", bare)
                        )
                    self.assertEqual(never.call_count, 0)

    def test_bl149a_t3_enabled(self):
        with temp_dir(prefix="pl-test-bl149a-t3e-") as tmp:
            with mock.patch.dict(os.environ):
                os.environ.pop("GEMINI_API_KEY", None)
                os.environ.pop("PACKLEADER_NAG_MODEL", None)
                _pack_gemini(tmp)
                self.assertTrue(nag_model.enabled(tmp))
                _pack_text(tmp, MINIMAL_TOML)
                self.assertFalse(nag_model.enabled(tmp))
                _pack_text(tmp, GEMINI_TOML)
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_NAG_MODEL": "off"}
                ):
                    self.assertFalse(nag_model.enabled(tmp))
                _pack_text(tmp, MINIMAL_TOML)
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_NAG_MODEL": "gemini"}
                ):
                    self.assertTrue(nag_model.enabled(tmp))
                _pack_text(
                    tmp, MINIMAL_TOML + '\n[nag]\nmodel = "x"\n'
                )
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_NAG_MODEL": "gemini"}
                ):
                    self.assertTrue(nag_model.enabled(tmp))  # env wins; ask() refuses (T3 i)
                os.environ.pop("PACKLEADER_NAG_MODEL", None)
                self.assertFalse(nag_model.enabled(tmp))


class T4ModelRouteTest(unittest.TestCase):
    def test_bl149a_t4_run_block(self):
        good = "I can take A or B.\n\nDone: x\nOngoing: none\nLeft: nothing"
        asked = "Fixed.\n\nWhich option do you want?"
        with temp_dir(prefix="pl-test-bl149a-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl149a-t4home-") as htmp:
                _write_pack(
                    tmp, MINIMAL_TOML + '\n[nag]\nmodel = "gemini"\n'
                )
                with _env():
                    with mock.patch.object(
                        nag_model, "ask", return_value=0.9
                    ):
                        out = _stop(tmp, htmp, good)
                    payload = _block_payload(out)
                    lines = payload["reason"].splitlines()
                    self.assertEqual(
                        lines[0],
                        "Packleader: your reply asks the owner something you can decide yourself (gemini-decision-2 scores this 0.90 on 0 to 1; 0.50 or more sends a reply back).",
                    )
                    self.assertEqual(
                        lines[1:],
                        nag._decide_reason("").splitlines()[1:],
                    )
                    with mock.patch.object(
                        nag_model, "ask", return_value=0.1
                    ):
                        out = _stop(tmp, htmp, asked)
                    self.assertNotIn("asking the owner", out)
                    self.assertNotIn("decide yourself", out)
                    with mock.patch.object(
                        nag_model, "ask", return_value=None
                    ):
                        out = _stop(tmp, htmp, asked)
                    self.assertEqual(
                        _block_payload(out)["reason"],
                        nag._decide_reason("Which option do you want?"),
                    )
                _pack_text(tmp, MINIMAL_TOML)
                with _env():
                    with mock.patch.object(
                        nag_model,
                        "ask",
                        side_effect=AssertionError("ask called"),
                    ):
                        out = _stop(tmp, htmp, asked)
                    self.assertEqual(
                        _block_payload(out)["reason"],
                        nag._decide_reason("Which option do you want?"),
                    )


class T5ConfigTest(unittest.TestCase):
    def test_bl149a_t5_nag_config_and_settings(self):
        base = {
            "version": "0.0.1",
            "schema": 1,
            "product": "acme",
            "members": {"api": {"role": "api", "base": "main"}},
        }
        good = dict(base)
        good["nag"] = {"model": "gemini", "scrub_file": "w.txt"}
        self.assertEqual(config.validate(good), ([], []))
        bad = dict(base)
        bad["nag"] = {"model": "x"}
        errors, _warnings = config.validate(bad)
        self.assertIn("nag.model: must be one of off, gemini", errors)
        bad = dict(base)
        bad["nag"] = {"scrub_file": ""}
        errors, _warnings = config.validate(bad)
        self.assertIn(
            "nag.scrub_file: expected non-empty string", errors
        )
        bad = dict(base)
        bad["nag"] = {"other": 1}
        errors, warnings = config.validate(bad)
        self.assertIn("unknown key 'nag.other' ignored", warnings)
        bad = dict(base)
        bad["nag"] = 3
        errors, _warnings = config.validate(bad)
        self.assertIn("nag: expected table, got int", errors)
        self.assertEqual(settings.find("nag.model").default, "off")
        self.assertEqual(
            settings.CHOICES["nag.model"], ("off", "gemini")
        )
        self.assertEqual(settings.find("nag.scrub_file").kind, "str")


class T6NagEnvTest(unittest.TestCase):
    def test_bl149a_t6_nag_env_pops_model_keys(self):
        with mock.patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "k", "PACKLEADER_NAG_MODEL": "gemini"},
        ):
            with test_nag._nag_env():
                self.assertNotIn("GEMINI_API_KEY", os.environ)
                self.assertNotIn("PACKLEADER_NAG_MODEL", os.environ)
            with _env(GEMINI_API_KEY="t"):
                self.assertEqual(os.environ.get("GEMINI_API_KEY"), "t")


if __name__ == "__main__":
    unittest.main()
