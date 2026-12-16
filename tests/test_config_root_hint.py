"""BL-94: missing product.toml under a git checkout hints at --root (Do 2)."""

import os
import unittest
from pathlib import Path

from packleader import config
from tests.support import temp_dir


class Bl94RootHintTest(unittest.TestCase):
    def test_bl94_t1_worktree_root_hint(self):
        with temp_dir(prefix="pl-test-bl94-t1-") as root:
            git_path = Path(root) / ".git"
            with open(git_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("gitdir: x\n")
            loaded = config.load(root)
            self.assertEqual(len(loaded.errors), 1)
            message = loaded.errors[0]
            self.assertIn("--root must be the project root", message)
            self.assertIn(str(root), message)
            self.assertTrue(message.endswith("run pl init to create it)"))

    def test_bl94_t2_clone_root_hint(self):
        with temp_dir(prefix="pl-test-bl94-t2-") as root:
            os.mkdir(Path(root) / ".git")
            loaded = config.load(root)
            self.assertEqual(len(loaded.errors), 1)
            message = loaded.errors[0]
            self.assertIn("--root must be the project root", message)
            self.assertIn(str(root), message)
            self.assertTrue(message.endswith("run pl init to create it)"))

    def test_bl94_t3_plain_root_unchanged(self):
        with temp_dir(prefix="pl-test-bl94-t3-") as root:
            loaded = config.load(root)
            self.assertEqual(
                loaded.errors,
                [
                    "%s: not found (run pl init to create it)"
                    % (Path(root) / ".packleader" / "product.toml")
                ],
            )


if __name__ == "__main__":
    unittest.main()
