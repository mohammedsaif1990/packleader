"""Declined findings still count until a new review suppresses them (BL-184)."""

import contextlib
import io
import os
import re
import tempfile
import unittest
from unittest import mock

from packleader import cli
from tests.test_policy import MINIMAL_TOML, _run_cli, _write_pack

_ENV = None


def setUpModule():
    global _ENV
    _ENV = mock.patch.dict(
        os.environ,
        {
            "PACKLEADER_USER_POLICY": os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "no_such_user_policy.toml"
            )
        },
    )
    _ENV.start()


def tearDownModule():
    _ENV.stop()


class DeclinedFindingTest(unittest.TestCase):
    def _show_lines(self, table):
        with tempfile.TemporaryDirectory(prefix="pl-test-bl184-") as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[policy]\n" + table)
            code, out, err = _run_cli(["policy", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        return out.splitlines()

    def test_t1_the_line_stands_between_clean_and_action(self):
        tables = [
            "auto_merge_when_clean = true\n",
            "auto_merge_when_clean = true\nmax_review_fix_rounds = 2\n",
        ]
        for table in tables:
            with self.subTest(table=table):
                lines = self._show_lines(table)
                self.assertGreaterEqual(len(lines), 3)
                heads = [line.split(":")[0] for line in lines[-4:-1]]
                self.assertEqual(heads, ["clean", "declined", "action"])
                declined = lines[-3]
                self.assertIn(
                    "still counts, until a new review lists it under `suppressed`",
                    declined,
                )
                self.assertIn("high-risk domain", declined)
                self.assertIn("ask the owner", declined)

    def test_t2_no_line_when_the_owner_is_asked_anyway(self):
        lines = self._show_lines("auto_merge_when_clean = false\n")
        for line in lines:
            self.assertFalse(line.startswith("declined:"))


class ReviewMajorHelpTest(unittest.TestCase):
    def test_t3_the_help_says_what_to_count(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["policy", "verdict", "--help"])
        self.assertEqual(ctx.exception.code, 0)
        flat = re.sub(r"\s+", " ", out.getvalue())
        self.assertIn(
            "Critical and Major findings in the `findings` list of the last review",
            flat,
        )


if __name__ == "__main__":
    unittest.main()
