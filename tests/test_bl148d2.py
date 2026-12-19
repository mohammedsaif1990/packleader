"""Policy matches the new loop rules: no review cap, no judge-tries stop (BL-148d2)."""

import os
import tempfile
import unittest
from unittest import mock

from packleader import policy, settings
from tests.test_policy import _run_cli, _write_pack, MINIMAL_TOML

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml")})
    _ENV.start()


def tearDownModule():
    _ENV.stop()


GREEN = {"judge_score": 9, "judge_tries": 1, "diff_verified": True, "gates_green": True, "failures_proven_preexisting": False, "review_critical_or_major": 0, "review_fix_rounds": 0, "stops_hit": []}
ON = {"policy": {"auto_merge_when_clean": True}}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Bl148d2T1StopsAndDefaultTest(unittest.TestCase):
    def test_bl148d2_t1_stops_and_default(self):
        self.assertEqual(len(policy.STOP_FOR), 5)
        for item in policy.STOP_FOR:
            self.assertNotIn("3 tries", item)
        self.assertIsNone(policy.effective({})["max_review_fix_rounds"])
        self.assertEqual(policy.effective({"policy": {"max_review_fix_rounds": 3}})["max_review_fix_rounds"], 3)


class Bl148d2T2ShowUnlimitedTest(unittest.TestCase):
    def test_bl148d2_t2_show_unlimited(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl148d2-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n")
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("max_review_fix_rounds: unlimited\n", out)
        self.assertIn("no cap on review-driven fix rounds\n", out)
        with tempfile.TemporaryDirectory(prefix="pl-test-bl148d2-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\nmax_review_fix_rounds = 1\n")
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("max_review_fix_rounds: 1\n", out)
        self.assertIn("at most 1 review-driven fix rounds\n", out)


class Bl148d2T3NoRoundsCapTest(unittest.TestCase):
    def test_bl148d2_t3_no_rounds_cap(self):
        base = policy.effective(ON)
        self.assertEqual(policy.verdict(base, dict(GREEN, review_fix_rounds=9)), (True, []))
        capped = policy.effective({"policy": {"auto_merge_when_clean": True, "max_review_fix_rounds": 2}})
        self.assertEqual(
            policy.verdict(capped, dict(GREEN, review_fix_rounds=3)),
            (False, ["review fix rounds over maximum"]),
        )
        zero = policy.effective({"policy": {"auto_merge_when_clean": True, "max_review_fix_rounds": 0}})
        self.assertEqual(
            policy.verdict(zero, dict(GREEN, review_fix_rounds=1)),
            (False, ["review fix rounds over maximum"]),
        )


class Bl148d2T4JudgeAcceptedTest(unittest.TestCase):
    def test_bl148d2_t4_judge_accepted(self):
        base = policy.effective(ON)
        self.assertEqual(policy.verdict(base, dict(GREEN, judge_score=7, judge_accepted=True)), (True, []))
        self.assertEqual(
            policy.verdict(base, dict(GREEN, judge_score=7, judge_accepted=False)),
            (False, ["judge score under minimum"]),
        )
        facts = dict(GREEN, judge_score=7)
        self.assertNotIn("judge_accepted", facts)
        self.assertEqual(policy.verdict(base, facts), (False, ["judge score under minimum"]))


class Bl148d2T5CliJudgeAcceptedTest(unittest.TestCase):
    def test_bl148d2_t5_cli_judge_accepted(self):
        pack = MINIMAL_TOML + "\n[policy]\nauto_merge_when_clean = true\n"
        with tempfile.TemporaryDirectory(prefix="pl-test-bl148d2-") as tmp:
            _write_pack(tmp, pack)
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "7", "--judge-accepted", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "5"])
        self.assertEqual((code, out, err), (0, "AUTO-MERGE: yes\n", ""))
        with tempfile.TemporaryDirectory(prefix="pl-test-bl148d2-") as tmp:
            _write_pack(tmp, pack)
            code, out, err = _run_cli(["policy", "verdict", "--root", tmp, "--judge-score", "7", "--diff-verified", "--gates-green", "--review-major", "0", "--review-fix-rounds", "5"])
        self.assertEqual((code, out, err), (1, "AUTO-MERGE: no (judge score under minimum)\n", ""))


class Bl148d2T6SettingDefaultTest(unittest.TestCase):
    def test_bl148d2_t6_setting_default(self):
        self.assertIsNone(settings.find("policy.max_review_fix_rounds").default)
        with tempfile.TemporaryDirectory(prefix="pl-test-bl148d2-") as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, err = _run_cli(["config", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("policy.max_review_fix_rounds = (none)  (default)", out.splitlines())


class Bl148d2T7DocsTest(unittest.TestCase):
    def test_bl148d2_t7_docs(self):
        with open(os.path.join(ROOT, "docs", "manual.md"), encoding="utf-8") as handle:
            manual = handle.read()
        with open(os.path.join(ROOT, "docs", "demo.md"), encoding="utf-8") as handle:
            demo = handle.read()
        self.assertNotIn("after 3 tries", manual)
        self.assertIn("The judge loop and the review loop have no cap", manual)
        self.assertNotIn("after 3 tries", demo)
        self.assertIn("max_review_fix_rounds: unlimited", demo)


if __name__ == "__main__":
    unittest.main()
