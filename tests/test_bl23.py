"""BL-23: confine the claude read-only form (tests T1-T5)."""

import dataclasses
import unittest
from unittest import mock

from packleader.agents import canary, shipped, template

NEW_RO = (
    "claude",
    "-p",
    "--model",
    "{model}",
    "--effort",
    "{effort}",
    "--permission-mode",
    "default",
    "--tools",
    "Read,Glob,Grep,Write",
    "--allowedTools",
    "Read",
    "Glob",
    "Grep",
    "Edit(.packleader/run/**)",
    "--strict-mcp-config",
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--no-session-persistence",
    "{prompt}",
)

OLD_RO = (
    "claude",
    "-p",
    "--model",
    "{model}",
    "--effort",
    "{effort}",
    "--permission-mode",
    "acceptEdits",
    "--tools",
    "Read,Glob,Grep,Write",
    "--strict-mcp-config",
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--no-session-persistence",
    "{prompt}",
)

CLAUDE_RW = (
    "claude",
    "-p",
    "--model",
    "{model}",
    "--effort",
    "{effort}",
    "--permission-mode",
    "acceptEdits",
    "--tools",
    "Read,Edit,Write,Glob,Grep,Bash",
    "--allowedTools",
    "Bash",
    "--disallowedTools",
    "Bash(git push:*)",
    "Bash(git commit:*)",
    "--strict-mcp-config",
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--no-session-persistence",
    "{prompt}",
)


class Bl23Test(unittest.TestCase):
    def test_bl23_t1_ro_argv_exact(self):
        self.assertEqual(shipped.SHIPPED["claude"].ro, NEW_RO)

    def test_bl23_t2_ro_allow_list(self):
        ro = shipped.SHIPPED["claude"].ro
        self.assertEqual(
            list(ro[ro.index("--allowedTools") + 1 : ro.index("--strict-mcp-config")]),
            ["Read", "Glob", "Grep", "Edit(.packleader/run/**)"],
        )
        self.assertNotIn("acceptEdits", ro)
        self.assertNotIn("Bash", ro)
        self.assertNotIn("Write", ro)

    def test_bl23_t3_rw_unchanged(self):
        self.assertEqual(shipped.SHIPPED["claude"].rw, CLAUDE_RW)

    def test_bl23_t4_render_ro_argv(self):
        with mock.patch.object(template.shutil, "which", return_value="<which>"):
            argv = template.render(
                shipped.SHIPPED["claude"], "ro", workdir="/w", prompt="go"
            )
        self.assertEqual(
            argv,
            [
                "<which>",
                "-p",
                "--model",
                "claude-sonnet-5-5",
                "--effort",
                "medium",
                "--permission-mode",
                "default",
                "--tools",
                "Read,Glob,Grep,Write",
                "--allowedTools",
                "Read",
                "Glob",
                "Grep",
                "Edit(.packleader/run/**)",
                "--strict-mcp-config",
                "--setting-sources",
                "",
                "--disable-slash-commands",
                "--no-session-persistence",
                "go",
            ],
        )

    def test_bl23_t5_cmd_hash_changes_for_ro(self):
        changed = canary.cmd_hash(
            dataclasses.replace(shipped.SHIPPED["claude"], ro=OLD_RO), "m", "e"
        )
        current = canary.cmd_hash(shipped.SHIPPED["claude"], "m", "e")
        self.assertNotEqual(current, changed)
        self.assertEqual(
            current,
            canary.cmd_hash(
                dataclasses.replace(shipped.SHIPPED["claude"], ro=NEW_RO),
                "m",
                "e",
            ),
        )


if __name__ == "__main__":
    unittest.main()
