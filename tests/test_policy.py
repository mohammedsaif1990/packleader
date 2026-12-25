"""Auto-merge policy config table and `pl policy show` (BL-73a)."""

import contextlib
import io
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, config

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


def _write_pack(root, text):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    path = pack_dir / "product.toml"
    path.write_text(text, encoding="utf-8")
    return path


MINIMAL_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.api]
role = "api"
base = "main"
"""


def _minimal_data():
    return tomllib.loads(MINIMAL_TOML)


def _read_from(root):
    return "read from: %s\n" % os.path.join(os.path.abspath(root), ".packleader", "product.toml")


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return (code, out.getvalue(), err.getvalue())


DEFAULT_STOPS = [
    "a database schema change or migration",
    "a database write",
    "a deploy (a merge is not a deploy)",
    "an unresolved Major finding in a high-risk domain",
    "a test failure not proven pre-existing on the base",
]

DECLINED = (
    "declined: a Critical or Major finding that you declined still counts, until "
    "a new review lists it under `suppressed` and no longer under `findings`; in a "
    "high-risk domain it stays unresolved, so ask the owner\n"
)

DEFAULT_SHOW = (
    "auto_merge_when_clean: off\n"
    "min_judge_score: 8\n"
    "max_review_fix_rounds: unlimited\n"
    "merged_card_state: REVIEW\n"
    "stop_for:\n"
    + "".join("- %s\n" % item for item in DEFAULT_STOPS)
    + "action: ask the owner before opening or merging an MR\n"
)


class ConfigPolicyTableTest(unittest.TestCase):
    def test_bl73a_t1_config_policy_table(self):
        data = _minimal_data()
        data["policy"] = {
            "auto_merge_when_clean": True,
            "min_judge_score": 9,
            "max_review_fix_rounds": 0,
            "merged_card_state": "REVIEW",
            "extra_stop_for": ["a change to billing"],
        }
        self.assertEqual(config.validate(data), ([], []))
        data = _minimal_data()
        data["policy"] = {"surprise": 1}
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, ["unknown key 'policy.surprise' ignored"])
        data = _minimal_data()
        data["policy"] = 3
        errors, warnings = config.validate(data)
        self.assertEqual(errors, ["policy: expected table, got int"])
        data = _minimal_data()
        self.assertEqual(config.validate(data), ([], []))


class ConfigValueErrorsTest(unittest.TestCase):
    def test_bl73a_t2_config_value_errors(self):
        cases = [
            ({"auto_merge_when_clean": "yes"},
             "policy.auto_merge_when_clean: expected true or false"),
            ({"auto_merge_when_clean": 1},
             "policy.auto_merge_when_clean: expected true or false"),
            ({"min_judge_score": 0},
             "policy.min_judge_score: expected integer 1 to 10"),
            ({"min_judge_score": 11},
             "policy.min_judge_score: expected integer 1 to 10"),
            ({"min_judge_score": True},
             "policy.min_judge_score: expected integer 1 to 10"),
            ({"min_judge_score": "8"},
             "policy.min_judge_score: expected integer 1 to 10"),
            ({"max_review_fix_rounds": -1},
             "policy.max_review_fix_rounds: expected integer 0 to 10"),
            ({"max_review_fix_rounds": 11},
             "policy.max_review_fix_rounds: expected integer 0 to 10"),
            ({"max_review_fix_rounds": False},
             "policy.max_review_fix_rounds: expected integer 0 to 10"),
            ({"max_review_fix_rounds": 2.5},
             "policy.max_review_fix_rounds: expected integer 0 to 10"),
            ({"merged_card_state": ""},
             "policy.merged_card_state: expected non-empty string"),
            ({"merged_card_state": "  "},
             "policy.merged_card_state: expected non-empty string"),
            ({"merged_card_state": 5},
             "policy.merged_card_state: expected non-empty string"),
            ({"extra_stop_for": "x"},
             "policy.extra_stop_for: expected list of strings"),
            ({"extra_stop_for": [""]},
             "policy.extra_stop_for: expected list of strings"),
            ({"extra_stop_for": [" "]},
             "policy.extra_stop_for: expected list of strings"),
            ({"extra_stop_for": [3]},
             "policy.extra_stop_for: expected list of strings"),
        ]
        for table, expected in cases:
            with self.subTest(table=table):
                data = _minimal_data()
                data["policy"] = table
                errors, _warnings = config.validate(data)
                self.assertEqual(errors, [expected])


class ShowDefaultsOffTest(unittest.TestCase):
    def test_bl73a_t3_show_defaults_off(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-policy-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(out, DEFAULT_SHOW + _read_from(tmp))


class ShowOnWithExtrasTest(unittest.TestCase):
    def test_bl73a_t4_show_on_with_extras(self):
        text = (
            MINIMAL_TOML
            + "\n[policy]\n"
            + "auto_merge_when_clean = true\n"
            + "min_judge_score = 9\n"
            + "max_review_fix_rounds = 1\n"
            + 'merged_card_state = "IN REVIEW"\n'
            + 'extra_stop_for = ["a change to billing", '
            + '"a deploy (a merge is not a deploy)", '
            + '" a change to billing "]\n'
        )
        expected = (
            "auto_merge_when_clean: on\n"
            "min_judge_score: 9\n"
            "max_review_fix_rounds: 1\n"
            "merged_card_state: IN REVIEW\n"
            "stop_for:\n"
            + "".join("- %s\n" % item for item in DEFAULT_STOPS)
            + "- a change to billing\n"
            + "clean: judge score at least 9, diff verified, gates and tests green "
            "(failures proven pre-existing on the base), review with no Critical "
            "or Major finding and at most 1 review-driven fix rounds\n"
            + DECLINED
            + "action: when the round is clean, open the MR and merge it without "
            "asking the owner, then report; stop and ask the owner for any "
            "stop_for item; a merged card goes to IN REVIEW\n"
        )
        with tempfile.TemporaryDirectory(prefix="pl-test-policy-") as tmp:
            _write_pack(tmp, text)
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(out, expected + _read_from(tmp))


class ShowErrorsAndWarningsTest(unittest.TestCase):
    def test_bl73a_t5_show_errors_and_warnings(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-policy-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nmin_judge_score = 12\n")
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(
            err,
            "packleader: error: policy.min_judge_score: "
            "expected integer 1 to 10\n",
        )
        with tempfile.TemporaryDirectory(prefix="pl-test-policy-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nsurprise = 1\n")
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(
            err, "packleader: warning: unknown key 'policy.surprise' ignored\n"
        )
        self.assertEqual(out, DEFAULT_SHOW + _read_from(tmp))


if __name__ == "__main__":
    unittest.main()
