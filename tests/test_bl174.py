"""BL-174: one judge history per project, whatever checkout the judge ran in."""

import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import worktree
from packleader.judge import history as _history
from tests.support import temp_dir
from tests.test_judge_run import needs_git
from tests.test_put import _put_setup, _run_cli


def _judged(folder):
    """Write the brief text under `folder`; return (path, sha1)."""
    path = os.path.join(folder, "audit", "01-x", "brief_app_r1.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("# brief\n\nDo it.\n")
    with open(path, "rb") as handle:
        sha = hashlib.sha1(handle.read()).hexdigest()
    return path, sha


@needs_git
class Bl174Test(unittest.TestCase):
    def test_bl174_t1_one_store_for_both_checkouts(self):
        with temp_dir(prefix="pl-test-bl174-") as tmp:
            repo, _batch, brief, _sha, wt = _put_setup(tmp)
            wt = str(wt)
            copy, _copy_sha = _judged(wt)
            for sub_root in (repo, wt):
                os.makedirs(
                    os.path.join(sub_root, "sub"), exist_ok=True
                )
            got = [
                _history.history_file(root, doc)
                for root in (repo, wt)
                for doc in (brief, copy)
            ]
            first = os.path.normcase(os.path.realpath(str(got[0])))
            for path in got[1:]:
                self.assertEqual(
                    os.path.normcase(os.path.realpath(str(path))),
                    first,
                )
            want_base = os.path.normcase(
                os.path.realpath(
                    os.path.join(repo, ".packleader", "judge")
                )
            )
            self.assertTrue(first.startswith(want_base))
            self.assertEqual(
                _history.state_name(repo, copy),
                _history.state_name(repo, brief),
            )
            for root in (repo, wt):
                self.assertEqual(
                    os.path.realpath(str(_history.store(root))),
                    os.path.realpath(
                        os.path.join(repo, ".packleader", "judge")
                    ),
                )
            self.assertEqual(
                os.path.realpath(
                    worktree.main_folder(os.path.join(wt, "sub"))
                ),
                os.path.realpath(os.path.join(repo, "sub")),
            )
            self.assertEqual(
                worktree.main_folder(os.path.join(repo, "sub")),
                os.path.abspath(os.path.join(repo, "sub")),
            )
            self.assertEqual(
                worktree.main_folder(tmp), os.path.abspath(tmp)
            )
            with mock.patch("packleader.worktree._git") as mock_git:
                worktree.main_folder(os.path.join(repo, "sub"))
                mock_git.assert_not_called()

    def test_bl174_t2_put_finds_worktree_judgement(self):
        with temp_dir(prefix="pl-test-bl174-") as tmp:
            repo, batch_dir, brief, _sha, wt = _put_setup(tmp)
            wt = str(wt)
            _history.history_file(repo, brief).unlink()
            _judged(repo)
            copy, copy_sha = _judged(wt)
            hist = _history.history_file(wt, copy)
            hist.parent.mkdir(parents=True, exist_ok=True)
            hist.write_text(
                json.dumps([{"result": "ok", "doc_sha1": copy_sha}])
                + "\n",
                encoding="utf-8",
            )
            self.assertFalse(
                (Path(wt) / ".packleader" / "judge").exists()
            )
            code, out, _err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 0)
            self.assertIn("round 1 for app", out)

    def test_bl174_t3_old_bare_stem_is_ignored(self):
        with temp_dir(prefix="pl-test-bl174-") as tmp:
            repo, batch_dir, brief, _sha, _wt = _put_setup(tmp)
            _history.history_file(repo, brief).unlink()
            legacy = (
                Path(repo) / ".packleader" / "judge" / "brief_app_r1"
                / "history.json"
            )
            legacy.parent.mkdir(parents=True, exist_ok=True)
            other = hashlib.sha1(b"other text\n").hexdigest()
            legacy.write_text(
                json.dumps([{"result": "ok", "doc_sha1": other}])
                + "\n",
                encoding="utf-8",
            )
            code, _out, err = _run_cli(
                ["put", batch_dir, brief, "--worktree", "feat-a",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("has no judge history under", err)
            self.assertNotIn("changed since", err)

    def test_bl174_t4_state_names_stay(self):
        with temp_dir(prefix="pl-test-bl174-") as tmp:
            repo, _batch, brief, _sha, _wt = _put_setup(tmp)
            want = "brief_app_r1-" + hashlib.sha1(
                "audit/01-x/brief_app_r1.md".encode("utf-8")
            ).hexdigest()[:8]
            self.assertEqual(_history.state_name(repo, brief), want)
            self.assertEqual(
                _history.state_name(
                    repo, os.path.join(repo, "doc.md")
                ),
                "doc",
            )


if __name__ == "__main__":
    unittest.main()
