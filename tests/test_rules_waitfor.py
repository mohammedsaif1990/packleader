"""Rules waitfor bullet tests for BL-87b (Do 3)."""

import unittest
from pathlib import Path

from packleader import rules
from tests.support import temp_dir


def _read(path):
    with open(path, "r", encoding="utf-8", newline="\n") as handle:
        return handle.read()


WAITFOR_LINE = '- Never end a reply with "I will go on when X ends" unless a watcher for X runs: for a build, a review or any process or file that is not a `pl` job, start `pl waitfor --pid <pid>` or `pl waitfor --file <path> --timeout <minutes>` with run_in_background, so its notice wakes you.'
WAIT_LINE = "  `pl wait <job id>` stays the way to wait for a `pl` job."


class Bl87bRulesWaitforTest(unittest.TestCase):
    def test_bl87b_t1_block_v8_has_waitfor_bullet(self):
        self.assertEqual(rules.RULES_VERSION, 12)
        block = rules.render()
        self.assertTrue(
            block.startswith("<!-- packleader:rules begin v12 -->")
        )
        self.assertIn(WAITFOR_LINE, block)
        self.assertIn(WAIT_LINE, block)
        lines = block.split("\n")
        stall = next(
            i for i, line in enumerate(lines)
            if line.startswith("- Start every long command")
        )
        released = next(
            i for i, line in enumerate(lines)
            if line.startswith("- Use the released Packleader")
        )
        first = lines.index(WAITFOR_LINE)
        second = lines.index(WAIT_LINE)
        self.assertLess(stall, first)
        self.assertLess(first, second)
        self.assertLess(second, released)

    def test_bl87b_t2_install_over_v7_updates_to_v8(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-waitfor-t2-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    "before\n"
                    + "<!-- packleader:rules begin v7 -->\nold\n"
                    + "<!-- packleader:rules end -->\n"
                    + "after\n"
                )
            self.assertEqual(rules.install(path, block), "updated")
            text = _read(path)
            self.assertEqual(text.count("begin v12"), 1)
            self.assertNotIn("begin v7", text)
            self.assertTrue(text.startswith("before\n"))
            self.assertTrue(text.endswith("after\n"))


if __name__ == "__main__":
    unittest.main()
