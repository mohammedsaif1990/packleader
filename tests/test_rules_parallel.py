"""Parallel-by-default and stall-watchdog text tests for BL-81a (Do 4)."""

import unittest
from pathlib import Path

from packleader import nag, rules
from tests.support import temp_dir


IDLE_LINE = "- Parallel by default: whatever can run side by side should. When you start a job (Spark, a judge, gates, a build, a review), start the next independent task in the same reply: brief, judge or read the next item, write notes, work in another worktree. Run independent briefs, judges and gates side by side within the host's limits (one heavy build per host). Wait only when every open item depends on the running work or on the owner, and say so in one line."
STALL_LINE = "- Start every long command in the background so its completion reaches you, and set one fallback check at 10 to 20 minutes: read the job's .rc, .done and .out files yourself."
STALL_CONT = "  When you have been silent for 10 minutes, ask why, check that the process is alive and the output grows, and carry on; a completion notice may never come."
NAG_JOB_LINE = "If a job you started has not reported for 10 minutes, read its .rc, .done and .out files before anything else; a completion notice may never come."


class Bl81aRulesParallelTest(unittest.TestCase):
    def test_bl81a_t1_block_v7_has_idle_and_stall_bullets(self):
        self.assertEqual(rules.RULES_VERSION, 10)
        block = rules.render()
        self.assertTrue(
            block.startswith("<!-- packleader:rules begin v10 -->")
        )
        lines = block.split("\n")
        self.assertIn(IDLE_LINE, lines)
        self.assertIn(STALL_LINE, lines)
        self.assertIn(STALL_CONT, lines)
        keep = next(
            i for i, line in enumerate(lines)
            if line.startswith("- Keep tokens low")
        )
        idle = lines.index(IDLE_LINE)
        released = next(
            i for i, line in enumerate(lines)
            if line.startswith("- Use the released Packleader")
        )
        self.assertGreater(idle, keep)
        self.assertLess(idle, released)
        self.assertNotIn("v6", block)

    def test_bl81a_t2_nag_reason_mentions_job_files(self):
        reason = nag._reason("B.md", ["BL-1 x"])
        lines = reason.split("\n")
        self.assertTrue(lines[-1].startswith("Take the next item"))
        self.assertEqual(lines[-2], NAG_JOB_LINE)
        self.assertEqual(
            lines[0],
            "Packleader: no job or background task is running and the backlog"
            " has open items (B.md).",
        )
        self.assertIn("- BL-1 x", lines)

    def test_bl81a_t3_install_upgrades_v6_block(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-parallel-t3-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            before = "before text\n"
            after = "after text\n"
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    before
                    + "<!-- packleader:rules begin v6 -->\nold\n"
                    + "<!-- packleader:rules end -->\n"
                    + after
                )
            self.assertEqual(rules.install(path, block), "updated")
            with open(path, "r", encoding="utf-8", newline="\n") as handle:
                text = handle.read()
            self.assertEqual(text.count("begin v10"), 1)
            self.assertNotIn("begin v6", text)
            self.assertTrue(text.startswith(before))
            self.assertTrue(text.endswith(after))
            self.assertEqual(text.count(IDLE_LINE), 1)
            self.assertEqual(text.count(STALL_LINE), 1)
            self.assertEqual(rules.install(path, block), "unchanged")


if __name__ == "__main__":
    unittest.main()
