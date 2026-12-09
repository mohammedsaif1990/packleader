"""BL-47 `pl init` hint quotes a root that holds a space (audit/36)."""

import unittest
from pathlib import Path

from tests.support import temp_dir
from tests.test_init import _run


_QUOTE_CHARS = "&|<>^()';,!%{}[]"


def _needs_quotes(s):
    return any(c.isspace() or c in _QUOTE_CHARS for c in s)


class InitHintQuotingTest(unittest.TestCase):
    def test_bl47_t1_space_quoted(self):
        with temp_dir(prefix="pl-test-bl47-t1-") as tmp:
            target = Path(tmp) / "my shop"
            target.mkdir()
            code, out, err = _run(["init", "--root", str(target)])
            self.assertEqual(code, 0)
            self.assertIn(
                'next: pl config check --root "%s"' % str(target), out
            )

    def test_bl47_t2_plain_unquoted(self):
        with temp_dir(prefix="pl-test-bl47-t2-") as tmp:
            if _needs_quotes(tmp):
                self.skipTest("temp dir holds a space or listed character")
            target = str(Path(tmp) / "plain")
            code, out, err = _run(["init", "--root", target])
            self.assertEqual(code, 0)
            self.assertIn("next: pl config check --root %s" % target, out)
            self.assertNotIn(
                'next: pl config check --root "%s"' % target, out
            )

    def test_bl47_t3_ampersand_quoted(self):
        with temp_dir(prefix="pl-test-bl47-t3-") as tmp:
            target = Path(tmp) / "a&b"
            target.mkdir()
            code, out, err = _run(["init", "--root", str(target)])
            self.assertEqual(code, 0)
            self.assertTrue(
                out.rstrip().endswith('--root "%s"' % str(target)),
                out,
            )


if __name__ == "__main__":
    unittest.main()
