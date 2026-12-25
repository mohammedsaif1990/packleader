"""Stop hook auto-policy and footer tests for BL-148c."""

import io
import json
import os
import unittest
from unittest import mock

from packleader import config, nag, policy, settings
from tests.support import temp_dir
from tests.test_bl115 import _env
from tests.test_nag import _block_payload, _nag_env, _write


MINIMAL_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.api]
role = "api"
base = "main"
"""


def _write_pack(tmp, text):
    os.mkdir(os.path.join(tmp, ".packleader"))
    _write(os.path.join(tmp, ".packleader", "product.toml"), text)


def _stop(tmp, htmp, message=None, **extra):
    data = {"session_id": "s1", "cwd": tmp}
    if message is not None:
        data["last_assistant_message"] = message
    data.update(extra)
    out = io.StringIO()
    code = nag.run(io.StringIO(json.dumps(data)), home=htmp, out=out)
    assert code == 0
    return out.getvalue()


class T1PushPolicySettingTest(unittest.TestCase):
    def test_bl148c_t1_push_policy_setting(self):
        base = {
            "version": "0.0.1",
            "schema": 1,
            "product": "acme",
            "members": {"api": {"role": "api", "base": "main"}},
        }
        bad = dict(base)
        bad["policy"] = {"auto_push_when_clean": "yes"}
        errors, _warnings = config.validate(bad)
        self.assertIn(
            "policy.auto_push_when_clean: expected true or false", errors
        )
        good = dict(base)
        good["policy"] = {"auto_push_when_clean": True}
        errors, warnings = config.validate(good)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertIs(policy.effective({})["auto_push_when_clean"], False)
        self.assertIs(
            policy.effective({"policy": {"auto_push_when_clean": True}})[
                "auto_push_when_clean"
            ],
            True,
        )
        item = settings.find("policy.auto_push_when_clean")
        self.assertIsNotNone(item)
        self.assertEqual(item.kind, "bool")


class T2OpenQuestionAutoFlagsTest(unittest.TestCase):
    def test_bl148c_t2_open_question_auto_flags(self):
        self.assertEqual(
            nag._open_question(
                "Fixed.\n\nReady to merge, let me know.", True, False
            ),
            "Ready to merge, let me know.",
        )
        self.assertEqual(
            nag._open_question("Fixed.\n\nReady to merge, let me know."), ""
        )
        self.assertEqual(
            nag._open_question("Fixed.\n\nShould I push now?", False, True),
            "Should I push now?",
        )
        self.assertEqual(
            nag._open_question("Fixed.\n\nShould I push now?"), ""
        )
        self.assertEqual(
            nag._open_question(
                "Fixed.\n\nShould I merge and deploy?", True, True
            ),
            "",
        )
        self.assertEqual(
            nag._open_question(
                "Fixed.\n\nI will go after your go-ahead.", False, False
            ),
            "I will go after your go-ahead.",
        )
        self.assertEqual(
            nag._open_question("I'll go ahead and fix it.", False, False), ""
        )


class T3MergeAutoPolicyTest(unittest.TestCase):
    def test_bl148c_t3_merge_auto_policy(self):
        message = (
            "The round is clean.\n\nReady to merge, let me know.\n\n"
            "**Done:** x\n**Ongoing:** none\n**Left:** nothing"
        )
        with temp_dir(prefix="pl-test-bl148c-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl148c-t3home-") as htmp:
                _write_pack(
                    tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n"
                )
                with mock.patch(
                    "packleader.policy.user_auto_merge", return_value=None
                ):
                    with _env(PACKLEADER_NO_FOOTER=""):
                        reason = _block_payload(_stop(tmp, htmp, message))[
                            "reason"
                        ]
                self.assertTrue(
                    reason.startswith(
                        "Packleader: your reply ends by asking the owner:"
                    )
                )
        with temp_dir(prefix="pl-test-bl148c-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl148c-t3home-") as htmp:
                _write_pack(
                    tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = false\n"
                )
                with mock.patch(
                    "packleader.policy.user_auto_merge", return_value=None
                ):
                    with _env(PACKLEADER_NO_FOOTER=""):
                        self.assertEqual(_stop(tmp, htmp, message), "")
        with temp_dir(prefix="pl-test-bl148c-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl148c-t3home-") as htmp:
                _write_pack(tmp, MINIMAL_TOML)
                with mock.patch(
                    "packleader.policy.user_auto_merge", return_value=None
                ):
                    with _env(PACKLEADER_NO_FOOTER=""):
                        self.assertEqual(_stop(tmp, htmp, message), "")


class T4PushAutoPolicyTest(unittest.TestCase):
    def test_bl148c_t4_push_auto_policy(self):
        message = (
            "All green.\n\nShould I push now?\n\n"
            "**Done:** x\n**Ongoing:** none\n**Left:** nothing"
        )
        with temp_dir(prefix="pl-test-bl148c-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl148c-t4home-") as htmp:
                _write_pack(
                    tmp, MINIMAL_TOML + "\n[policy]\nauto_push_when_clean = true\n"
                )
                with mock.patch(
                    "packleader.policy.user_auto_merge", return_value=None
                ):
                    with _env(PACKLEADER_NO_FOOTER=""):
                        reason = _block_payload(_stop(tmp, htmp, message))[
                            "reason"
                        ]
                self.assertTrue(
                    reason.startswith(
                        "Packleader: your reply ends by asking the owner:"
                    )
                )
        with temp_dir(prefix="pl-test-bl148c-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl148c-t4home-") as htmp:
                _write_pack(
                    tmp, MINIMAL_TOML + "\n[policy]\nauto_push_when_clean = false\n"
                )
                with mock.patch(
                    "packleader.policy.user_auto_merge", return_value=None
                ):
                    with _env(PACKLEADER_NO_FOOTER=""):
                        self.assertEqual(_stop(tmp, htmp, message), "")


class T5FooterBlockTest(unittest.TestCase):
    def test_bl148c_t5_footer_block(self):
        plain = "All done, nothing to add."
        full = (
            "All done.\n\n**Done:** x\n**Ongoing:** none\n**Left:** nothing"
        )
        done_only = "All done.\n\n**Done:** x\n**Ongoing:** none"
        with temp_dir(prefix="pl-test-bl148c-t5-") as tmp:
            with temp_dir(prefix="pl-test-bl148c-t5home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                with _env(PACKLEADER_NO_FOOTER=""):
                    reason = _block_payload(_stop(tmp, htmp, plain))["reason"]
                self.assertTrue(
                    reason.startswith("Packleader: your reply has no footer.")
                )
                with _env(PACKLEADER_NO_FOOTER=""):
                    out = _stop(tmp, htmp, full)
                if out != "":
                    self.assertFalse(
                        _block_payload(out)["reason"].startswith(
                            "Packleader: your reply has no footer."
                        )
                    )
                with _env(PACKLEADER_NO_FOOTER=""):
                    out = _stop(tmp, htmp, done_only)
                if out != "":
                    self.assertFalse(
                        _block_payload(out)["reason"].startswith(
                            "Packleader: your reply has no footer."
                        )
                    )
                with _env():
                    out = _stop(tmp, htmp, plain)
                if out != "":
                    self.assertFalse(
                        _block_payload(out)["reason"].startswith(
                            "Packleader: your reply has no footer."
                        )
                    )
                with _env(PACKLEADER_NO_FOOTER=""):
                    self.assertEqual(
                        _stop(tmp, htmp, plain, stop_hook_active=True), ""
                    )


class T7ManualTest(unittest.TestCase):
    def test_bl148c_t7_manual(self):
        with open("docs/manual.md", encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("PACKLEADER_NO_FOOTER=1", text)
        self.assertIn("policy.auto_push_when_clean", text)
        self.assertIn(
            "`auto_merge_when_clean`, `auto_push_when_clean`, `extra_stop_for`",
            text,
        )


class T6NagEnvFooterDefaultTest(unittest.TestCase):
    def test_bl148c_t6_nag_env_footer_default(self):
        with _nag_env():
            self.assertEqual(os.environ["PACKLEADER_NO_FOOTER"], "1")
        with _nag_env(PACKLEADER_NO_FOOTER=""):
            self.assertNotIn("PACKLEADER_NO_FOOTER", os.environ)


if __name__ == "__main__":
    unittest.main()
