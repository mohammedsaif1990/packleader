"""BL-146b: worktree miss from inside a worktree names the main checkout."""

import contextlib
import io
import unittest
from pathlib import Path

from packleader import worktree
from tests.support import temp_dir
from tests.test_put import _put_setup, needs_git


def locate_err(root, slug):
    """Call worktree.locate with stderr captured; return (result, err_text)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        result = worktree.locate(str(root), slug)
    return (result, err.getvalue())


@needs_git
class Bl146bTest(unittest.TestCase):
    def test_t1_miss_from_inside_worktree_names_main(self):
        with temp_dir(prefix="pl-test-bl146b-") as tmp:
            repo, _b, _br, _s, wt = _put_setup(tmp)
            result, err = locate_err(wt, "feat-a")
            self.assertEqual(result, (None, 2))
            self.assertIn(
                "is itself a worktree of " + str(Path(repo).resolve()), err
            )
            self.assertIn(
                "run pl from " + str(Path(repo).resolve()), err
            )

    def test_t2_main_checkout_helper(self):
        with temp_dir(prefix="pl-test-bl146b-") as tmp:
            repo, _b, _br, _s, wt = _put_setup(tmp)
            self.assertEqual(
                worktree._main_checkout(str(wt)), Path(repo).resolve()
            )
            self.assertIsNone(worktree._main_checkout(repo))

    def test_t3_miss_from_main_checkout_keeps_old_text(self):
        with temp_dir(prefix="pl-test-bl146b-") as tmp:
            repo, _b, _br, _s, _wt = _put_setup(tmp)
            result, err = locate_err(repo, "nope")
            self.assertEqual(result, (None, 2))
            self.assertIn("run pl worktree add nope", err)
            self.assertNotIn("is itself a worktree", err)

    def test_t4_hit_from_main_checkout_still_finds_worktree(self):
        with temp_dir(prefix="pl-test-bl146b-") as tmp:
            repo, _b, _br, _s, wt = _put_setup(tmp)
            result, err = locate_err(repo, "feat-a")
            self.assertEqual(result[1], 0)
            self.assertEqual(
                Path(result[0][0]).resolve(), Path(wt).resolve()
            )


if __name__ == "__main__":
    unittest.main()
