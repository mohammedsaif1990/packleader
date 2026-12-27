"""Where `pl implement --accept` is offered, the report it needs is named (BL-234)."""

import unittest

from packleader.pipeline import rounds
from tests.support import temp_dir
from tests.test_bl119 import _set_implement
from tests.test_verify import _open_round, _run

REPORT = ".packleader/run/report_app_r1.md"


class AcceptReportTest(unittest.TestCase):
    def test_bl234_t1_the_refusal_names_the_report(self):
        text = rounds.implement_refusal({"implement": {"outcome": "FAILED"}}, 1, "app")
        self.assertIn("--accept needs the report %s; write it first" % REPORT, text)

    def test_bl234_t2_accept_without_a_report_says_to_write_it(self):
        with temp_dir(prefix="pl-test-bl234-") as tmp:
            ctx = _open_round(tmp)
            _set_implement(ctx, outcome="FAILED", job="j-0", detail="muse timed out")
            code, out, err = _run(
                ["implement", ctx["batch"], "--member", "app", "--round", "1", "--accept", "--root", ctx["root"]]
            )
            self.assertEqual(code, 2, out + err)
            self.assertIn("write the report there first, or run pl implement again to retry it", err)


if __name__ == "__main__":
    unittest.main()
