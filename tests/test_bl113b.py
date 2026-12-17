"""BL-113b: `pl put` names the root whose judge history it looked in."""

import unittest
from pathlib import Path

from tests.support import temp_dir
from tests.test_put import _put_setup, _run_cli, needs_git


@needs_git
class PutRootTest(unittest.TestCase):
    def test_t1_no_history_names_judge_folder(self):
        with temp_dir(prefix="pl-test-put-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            (Path(repo) / ".packleader" / "judge" / "brief_app_r1"
             / "history.json").unlink()
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("has no judge history under ", err)
            self.assertIn(
                str(Path(repo) / ".packleader" / "judge"), err)
            self.assertIn("with this --root first", err)
