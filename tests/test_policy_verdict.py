"""Auto-merge verdict and `pl policy verdict` (BL-73b)."""

import contextlib
import io
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, policy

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


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return (code, out.getvalue(), err.getvalue())


GREEN = {"judge_score": 9, "judge_tries": 1, "diff_verified": True, "gates_green": True, "failures_proven_preexisting": False, "review_critical_or_major": 0, "review_fix_rounds": 0, "stops_hit": []}
ON = {"policy": {"auto_merge_when_clean": True}}


class VerdictPolicyOffTest(unittest.TestCase):
    def test_bl73b_t1_verdict_policy_off(self):
        that = policy.effective({})
        self.assertEqual(policy.verdict(that, dict(GREEN)), (False, ["policy off"]))


class VerdictCleanIsYesTest(unittest.TestCase):
    def test_bl73b_t2_verdict_clean_is_yes(self):
        base = policy.effective(ON)
        self.assertEqual(policy.verdict(base, dict(GREEN)), (True, []))
        facts = dict(GREEN, judge_score=8)
        self.assertEqual(policy.verdict(base, facts), (True, []))
        facts = dict(GREEN, review_fix_rounds=2)
        self.assertEqual(policy.verdict(base, facts), (True, []))
        facts = dict(GREEN, gates_green=False, failures_proven_preexisting=True)
        self.assertEqual(policy.verdict(base, facts), (True, []))


class VerdictReasonsInOrderTest(unittest.TestCase):
    def test_bl73b_t3_verdict_reasons_in_order(self):
        base = policy.effective({"policy": {"auto_merge_when_clean": True, "max_review_fix_rounds": 2}})
        facts = {"judge_score": 7, "judge_tries": 3, "diff_verified": False, "gates_green": False, "failures_proven_preexisting": False, "review_critical_or_major": 1, "review_fix_rounds": 3, "stops_hit": ["a database write"]}
        self.assertEqual(
            policy.verdict(base, facts),
            (False, ["judge score under minimum", "diff not verified", "gates or tests not green", "review has a Critical or Major finding", "review fix rounds over maximum", "stop: a database write"]),
        )


class VerdictStopOrderTest(unittest.TestCase):
    def test_bl73b_t4_verdict_stop_order(self):
        base = policy.effective({"policy": {"auto_merge_when_clean": True, "extra_stop_for": ["a change to billing"]}})
        facts = dict(GREEN, stops_hit=["a change to billing", "a database write", "a text not in the list"])
        self.assertEqual(
            policy.verdict(base, facts),
            (False, ["stop: a database write", "stop: a change to billing", "stop: a text not in the list"]),
        )


class CliYesNoAndConfigTest(unittest.TestCase):
    def test_bl73b_t5_cli_yes_no_and_config(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n")
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "9", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0"])
        self.assertEqual((code, out, err), (0, "AUTO-MERGE: yes\n", ""))
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n")
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "7", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0"])
        self.assertEqual((code, out, err), (1, "AUTO-MERGE: no (judge score under minimum)\n", ""))
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "9", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0"])
        self.assertEqual((code, out, err), (1, "AUTO-MERGE: no (policy off)\n", ""))
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nmin_judge_score = 12\n")
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "9", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0"])
        self.assertEqual((code, out, err), (2, "", "packleader: error: policy.min_judge_score: expected integer 1 to 10\n"))


class CliBadFactsExit2Test(unittest.TestCase):
    def test_bl73b_t6_cli_bad_facts_exit_2(self):
        pack = MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n"
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, pack)
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "0", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0"])
        self.assertEqual((code, out, err), (2, "", "packleader: error: --judge-score must be 1 to 10\n"))
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, pack)
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "9", "--judge-tries", "0", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0"])
        self.assertEqual((code, out, err), (2, "", "packleader: error: --judge-tries must be >= 1\n"))
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, pack)
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "9", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0", "--stop", ""])
        self.assertEqual((code, out, err), (2, "", "packleader: error: --stop must not be empty\n"))


class CliStopItemIsStrippedTest(unittest.TestCase):
    def test_bl73b_t7_cli_stop_item_is_stripped(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-verdict-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n")
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "9", "--judge-tries", "1", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "0", "--stop", " a database write "])
        self.assertEqual((code, out, err), (1, "AUTO-MERGE: no (stop: a database write)\n", ""))


if __name__ == "__main__":
    unittest.main()
