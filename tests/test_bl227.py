"""`pl policy show` in a worktree says when the main checkout answers differently (BL-227)."""

import contextlib
import io
import subprocess
import unittest
from pathlib import Path

from packleader import policy
from tests.support import temp_dir

TOML = ('version = "0.0.1"\nschema = 1\nproduct = "demo"\n[members.app]\nrole = "app"\nbase = "main"\n'
        '[policy]\nauto_merge_when_clean = %s\n')
NOTE = "note: the main checkout's "


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _write(folder, value):
    pack = Path(folder) / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    (pack / "product.toml").write_text(TOML % value, encoding="utf-8", newline="\n")


def _repo(tmp):
    repo, tree = Path(tmp) / "repo", Path(tmp) / "tree"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "policy@example.com")
    _git(repo, "config", "user.name", "Policy")
    _write(repo, "false")
    _git(repo, "add", ".packleader/product.toml")
    _git(repo, "commit", "-m", "base")
    _git(repo, "worktree", "add", "-b", "side", str(tree))
    return repo, tree


def _show(root):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = policy.show(str(root))
    return code, out.getvalue()


class TwoCheckoutsTest(unittest.TestCase):
    def test_bl227_t1_a_worktree_names_the_main_checkout_that_differs(self):
        with temp_dir(prefix="pl-test-bl227-t1-") as tmp:
            repo, tree = _repo(tmp)
            _write(repo, "true")
            code, out = _show(tree)
            self.assertEqual(code, 0)
            note, last = out.strip().splitlines()[-2:]
            self.assertTrue(note.startswith(NOTE), out)
            self.assertIn("differs in auto_merge_when_clean; this worktree's file was read", note)
            self.assertTrue(last.startswith("read from: "), out)

    def test_bl227_t2_the_same_policy_and_the_main_checkout_get_no_note(self):
        with temp_dir(prefix="pl-test-bl227-t2-") as tmp:
            repo, tree = _repo(tmp)
            self.assertNotIn(NOTE, _show(tree)[1])
            _write(repo, "true")
            self.assertNotIn(NOTE, _show(repo)[1])

    def test_bl227_t3_a_main_checkout_without_a_pack_gets_no_note(self):
        with temp_dir(prefix="pl-test-bl227-t3-") as tmp:
            repo, tree = _repo(tmp)
            (repo / ".packleader" / "product.toml").unlink()
            code, out = _show(tree)
            self.assertEqual(code, 0)
            self.assertNotIn(NOTE, out)


if __name__ == "__main__":
    unittest.main()
