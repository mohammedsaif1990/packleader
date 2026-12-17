"""BL-128a: negated rule lines are not conflicts."""

import os
import unittest
from pathlib import Path

from packleader import health
from tests.support import temp_dir
from tests.test_health import _block, _write


class NegatedRuleTest(unittest.TestCase):
    def test_bl128a_t1_negated_poll_sleep(self):
        with temp_dir(prefix="pl-test-bl128-") as tmp:
            with temp_dir(prefix="pl-test-bl128-") as home:
                _write(
                    Path(tmp) / "CLAUDE.md",
                    _block()
                    + "\nNever use sleep 30 in a loop to poll the build.\n",
                )
                data = health.collect(
                    tmp,
                    home=home,
                    transcripts=os.path.join(tmp, "missing"),
                    days=7,
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertNotIn("conflict:poll-sleep", ids)
                self.assertIn("claude-md-conflicts", data["ok"])

    def test_bl128a_t2_negated_no_footer(self):
        with temp_dir(prefix="pl-test-bl128-") as tmp:
            with temp_dir(prefix="pl-test-bl128-") as home:
                _write(
                    Path(tmp) / "CLAUDE.md",
                    _block() + "\nDo not skip the Done footer line.\n",
                )
                data = health.collect(
                    tmp,
                    home=home,
                    transcripts=os.path.join(tmp, "missing"),
                    days=7,
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertNotIn("conflict:no-footer", ids)

    def test_bl128a_t3_plain_poll_sleep(self):
        with temp_dir(prefix="pl-test-bl128-") as tmp:
            with temp_dir(prefix="pl-test-bl128-") as home:
                _write(
                    Path(tmp) / "CLAUDE.md",
                    _block()
                    + "\nUse sleep 30 in a loop to poll the build.\n",
                )
                data = health.collect(
                    tmp,
                    home=home,
                    transcripts=os.path.join(tmp, "missing"),
                    days=7,
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertIn("conflict:poll-sleep", ids)

    def test_bl128a_t4_earlier_sentence_negation(self):
        with temp_dir(prefix="pl-test-bl128-") as tmp:
            with temp_dir(prefix="pl-test-bl128-") as home:
                _write(
                    Path(tmp) / "CLAUDE.md",
                    _block()
                    + "\nThis is not optional. Use sleep 30 in a loop to poll the build.\n",
                )
                data = health.collect(
                    tmp,
                    home=home,
                    transcripts=os.path.join(tmp, "missing"),
                    days=7,
                )
                ids = [item["id"] for item in data["findings"]]
                self.assertIn("conflict:poll-sleep", ids)


if __name__ == "__main__":
    unittest.main()
