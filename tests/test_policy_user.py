"""User-level auto-merge default (BL-82)."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packleader import policy


def _write_pack(root, text):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    path = pack_dir / "product.toml"
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def _write_user_file(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


MINIMAL_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.api]
role = "api"
base = "main"
"""


def _show_lines(root):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = policy.show(root)
    return code, out.getvalue()


class T1UserFileTurnsOnTest(unittest.TestCase):
    def test_bl82_t1_user_file_turns_auto_merge_on(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl82-t1-") as tmp:
            user_path = os.path.join(tmp, "user_policy.toml")
            _write_user_file(user_path, "[policy]\nauto_merge_when_clean = true\n")
            _write_pack(tmp, MINIMAL_TOML)
            with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": user_path}):
                self.assertIs(policy.user_auto_merge(), True)
                self.assertIs(policy.effective({}, True)["auto_merge_when_clean"], True)
                code, out = _show_lines(tmp)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "auto_merge_when_clean: on (user default)")
        action = next(line for line in lines if line.startswith("action:"))
        self.assertIn("without asking the owner", action)


class T2ProductSettingWinsTest(unittest.TestCase):
    def test_bl82_t2_product_setting_wins(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl82-t2a-") as tmp:
            user_path = os.path.join(tmp, "user_policy.toml")
            _write_user_file(user_path, "[policy]\nauto_merge_when_clean = true\n")
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = false\n")
            with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": user_path}):
                code, out = _show_lines(tmp)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "auto_merge_when_clean: off")
        with tempfile.TemporaryDirectory(prefix="pl-test-bl82-t2b-") as tmp:
            user_path = os.path.join(tmp, "user_policy.toml")
            _write_user_file(user_path, "[policy]\nauto_merge_when_clean = false\n")
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n")
            with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": user_path}):
                code, out = _show_lines(tmp)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "auto_merge_when_clean: on")


class T3BadUserFileIgnoredTest(unittest.TestCase):
    def test_bl82_t3_bad_user_file_is_ignored(self):
        cases = [
            ("missing", None),
            ("invalid", "[[[\nnot valid toml (((\n"),
            ("wrong-type", '[policy]\nauto_merge_when_clean = "yes"\n'),
            ("absent", "[policy]\nmin_judge_score = 9\n"),
        ]
        for name, text in cases:
            with self.subTest(case=name):
                with tempfile.TemporaryDirectory(prefix="pl-test-bl82-t3-") as tmp:
                    user_path = os.path.join(tmp, "user_policy.toml")
                    if text is not None:
                        _write_user_file(user_path, text)
                    with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": user_path}):
                        self.assertIsNone(policy.user_auto_merge())
                        self.assertIs(policy.effective({}, None)["auto_merge_when_clean"], False)


class T4HomeFallbackTest(unittest.TestCase):
    def test_bl82_t4_home_fallback(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl82-t4-") as tmp:
            home = Path(tmp)
            policy_dir = home / ".packleader"
            policy_dir.mkdir(parents=True, exist_ok=True)
            with open(policy_dir / "policy.toml", "w", encoding="utf-8", newline="\n") as handle:
                handle.write("[policy]\nauto_merge_when_clean = true\n")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PACKLEADER_USER_POLICY", None)
                with mock.patch("pathlib.Path.home", return_value=home):
                    self.assertIs(policy.user_auto_merge(), True)
            with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": ""}):
                with mock.patch("pathlib.Path.home", return_value=home):
                    self.assertIs(policy.user_auto_merge(), True)


class T5VerdictUsesUserDefaultTest(unittest.TestCase):
    def test_bl82_t5_verdict_uses_user_default(self):
        facts = {
            "judge_score": 9,
            "judge_tries": 1,
            "diff_verified": True,
            "gates_green": True,
            "failures_proven_preexisting": True,
            "review_critical_or_major": 0,
            "review_fix_rounds": 0,
            "stops_hit": [],
        }
        with tempfile.TemporaryDirectory(prefix="pl-test-bl82-t5-") as tmp:
            user_path = os.path.join(tmp, "user_policy.toml")
            _write_user_file(user_path, "[policy]\nauto_merge_when_clean = true\n")
            _write_pack(tmp, MINIMAL_TOML)
            with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": user_path}):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = policy.verdict_cli(tmp, dict(facts))
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "AUTO-MERGE: yes\n")
                stopped = dict(facts, stops_hit=["a database write"])
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = policy.verdict_cli(tmp, stopped)
                self.assertEqual(code, 1)
                self.assertIn("AUTO-MERGE: no", out.getvalue())


if __name__ == "__main__":
    unittest.main()
