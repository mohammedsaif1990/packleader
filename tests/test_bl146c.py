"""BL-146c: `pl put` refusal of an edited brief names how to allow small edits."""

import unittest
from pathlib import Path

from tests.support import temp_dir
from tests.test_bl121 import _set_edit_lines
from tests.test_put import _put_setup, _run_cli, needs_git


@needs_git
class PutRefusalHintTest(unittest.TestCase):
    def test_bl146c_t1_default_refusal_names_setting(self):
        with temp_dir(prefix="pl-test-bl146c-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            Path(brief).write_text("# brief\n\nDo it now.\n", encoding="utf-8")
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "judge it again (to place a small edit without a new try, "
                "set [judge] edit_lines = N in product.toml",
                err,
            )

    def test_bl146c_t2_no_copy_refusal_names_missing_text(self):
        with temp_dir(prefix="pl-test-bl146c-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            _set_edit_lines(repo, 3)
            Path(brief).write_text("# brief\n\nDo it now.\n", encoding="utf-8")
            code, _, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "the text of the judged brief was not kept",
                err,
            )


if __name__ == "__main__":
    unittest.main()
