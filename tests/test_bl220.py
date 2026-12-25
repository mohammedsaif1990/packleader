"""BL-220: a cite root in the member's own checkout does not hide the file at the ref."""

import os
import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_bl175a import LONG, SHORT, _repo
from tests.test_judge_run import _git, _run_cli, _write_repo, needs_git


@needs_git
class OwnFolderTest(unittest.TestCase):
    def test_own_checkout_is_read_after_the_ref(self):
        with temp_dir(prefix="pl-test-bl220-") as outer:
            own = os.path.join(outer, "own")
            os.makedirs(own)
            _repo(own, SHORT)
            at_ref = os.path.join(outer, "at_ref")
            _git("worktree", "add", "-q", "--detach", at_ref, cwd=own)
            Path(at_ref, "pkg", "mod.py").write_text(LONG, encoding="utf-8")
            Path(own, "notes.md").write_text(LONG, encoding="utf-8")
            for name in ("pkg/mod.py", "mod.py"):
                cite = "%s:%d" % (name, 5)
                problems, report = cites.scan(cite, [at_ref, own], [own], own=[own])
                self.assertEqual(problems, [], cite)
                self.assertIn("five", report)
            cite = "%s:%d" % ("notes.md", 5)
            problems, _ = cites.scan(cite, [at_ref, own], [own], own=[own])
            self.assertEqual(problems, [])

    def test_gate_at_a_ref_reads_the_ref_when_the_folder_is_behind(self):
        with temp_dir(prefix="pl-test-bl220-") as tmp:
            base = os.path.join(tmp, "base")
            os.makedirs(base)
            paths = _write_repo(base)
            doc = Path(paths["doc"])
            doc.write_text("See new.txt:2.\n" + doc.read_text(encoding="utf-8"), encoding="utf-8")
            tree = os.path.join(tmp, "tree")
            _git("worktree", "add", "-q", "--detach", tree, cwd=base)
            Path(tree, "new.txt").write_text("one\ntwo\n", encoding="utf-8")
            _git("add", "new.txt", cwd=tree)
            _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x", cwd=tree)
            _git("branch", "-f", "ahead", "HEAD", cwd=tree)
            Path(base, "new.txt").write_text("one\n", encoding="utf-8")
            code, out, _ = _run_cli(
                ["judge", "gate", paths["doc"], "--root", base, "--ref", "ahead", "--cite-root", base]
            )
            self.assertEqual(code, 0, out)
            self.assertTrue(out.strip().endswith("GATE: ok"))


if __name__ == "__main__":
    unittest.main()
