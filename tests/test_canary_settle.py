"""BL-96 stop-check settle window (tests T1-T2)."""

import os
import unittest
from unittest import mock

from packleader.agents import canary
from tests.support import temp_dir
from tests.test_canary import _make_tpl, _write_fake


class BL96SettleTest(unittest.TestCase):
    def test_bl96_t1_default_window(self):
        self.assertEqual(canary.STOP_SETTLE_S, 2.0)

    def test_bl96_t2_waits_for_slow_agent(self):
        with temp_dir(prefix="pl-test-bl96-t2-") as tmp:
            script = _write_fake(tmp)
            with temp_dir(prefix="pl-test-bl96-t2-cache-") as cache:
                with mock.patch.dict(
                    os.environ, {"PACKLEADER_CANARY_DIR": cache}
                ):
                    with mock.patch.object(canary, "STOP_SETTLE_S", 60.0):
                        res = canary.run_canary(
                            _make_tpl(script, "slow_quick"),
                            timeout_s=60,
                            poll_s=0.1,
                        )
                    self.assertEqual(res.checks["5"], "skip")
                    self.assertTrue(res.passed)


if __name__ == "__main__":
    unittest.main()
