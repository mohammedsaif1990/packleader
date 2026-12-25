"""The stop checks ask for one line and its footer (BL-218)."""

import unittest

from tests.test_bl204 import _Project, _owner, _say, _tool
from tests.test_nag import _block_payload, _nag_env


class CheckTextTest(unittest.TestCase):
    def test_bl218_t1_the_one_line_stands_above_the_footer(self):
        with _nag_env():
            p = _Project(self)
            out = p.stop([_owner(), _tool(), _say("Merged.")], "Merged.")
            self.assertIn("say that in one line above your footer", _block_payload(out)["reason"])


if __name__ == "__main__":
    unittest.main()
