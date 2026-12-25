"""Submodules: copied from a shallow or a sibling copy, and `pl worktree remove` works with them (BL-197)."""

import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import worktree
from tests.support import temp_dir
from tests.test_bl181b import _add_submodule, _alternates, _git, _make_main, _make_source, _run_cli, needs_git
from tests.test_remote_worktree import _cap_call, _pack


def _out(cwd, *args):
    done = subprocess.run(["git", *args], cwd=str(cwd), check=True, stdout=subprocess.PIPE, universal_newlines=True)
    return done.stdout.strip()


def _change(repo, text):
    (Path(repo) / "f.txt").write_text(text, encoding="utf-8")
    _git("commit", "-q", "-a", "-m", text, cwd=str(repo))


@needs_git
class SubmoduleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Build once: the source of lib with three commits, and the project app that uses the second one.

        The main checkout's own copy of lib is shallow and does not hold the first commit.
        """
        cls.enterClassContext(mock.patch.dict(os.environ, {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "protocol.file.allow",
            "GIT_CONFIG_VALUE_0": "always",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        }))
        cls.built = os.path.realpath(cls.enterClassContext(temp_dir(prefix="pl-test-bl197-")))
        cls.source = _make_source(cls.built, "libsrc")
        cls.first = _out(cls.source, "rev-parse", "HEAD")
        _change(cls.source, "two")
        cls.url = cls.source.as_uri()
        origin = _make_main(cls.built, "origin")
        _add_submodule(origin, cls.url, "lib")
        _change(cls.source, "three")
        cls.app = Path(cls.built) / "app"
        _git("clone", "-q", "-b", "main", str(origin), str(cls.app), cwd=cls.built)
        _git("submodule", "update", "--init", "--depth", "1", cwd=str(cls.app))

    def _project(self):
        """A copy of app in a folder of its own."""
        tmp = os.path.realpath(self.enterContext(temp_dir(prefix="pl-test-bl197-")))
        return Path(shutil.copytree(str(self.app), os.path.join(tmp, "app")))

    def _offline(self):
        """From here to the end of the test the source of lib cannot be reached."""
        gone = Path(self.built) / "gone"
        self.source.rename(gone)
        self.addCleanup(gone.rename, self.source)

    def _pl(self, repo, verb, slug, code=0):
        got, out, err = _run_cli(["worktree", verb, slug, "--root", str(repo)])
        self.assertEqual(got, code, err)
        return [line for line in out.splitlines() if line.startswith("submodule ")], err

    def test_bl197_t1_a_shallow_copy_of_the_main_checkout_is_used(self):
        repo = self._project()
        self._offline()
        lines, err = self._pl(repo, "add", "feat-a")
        lib = Path(str(repo) + "-wt") / "feat-a" / "lib"
        self.assertEqual(lines, ["submodule lib: taken from %s" % (repo / ".git" / "modules" / "lib")])
        self.assertEqual(err, "")
        self.assertEqual((lib / "f.txt").read_text(encoding="utf-8"), "two")
        self.assertEqual(_out(lib, "config", "remote.origin.url"), self.url)
        self.assertEqual(_alternates(repo), [])

    def test_bl197_t2_a_worktree_with_the_commit_is_used(self):
        repo = self._project()
        _git("update-index", "--cacheinfo", "160000,%s,lib" % self.first, cwd=str(repo))
        _git("commit", "-q", "-m", "older lib", cwd=str(repo))
        lines, _err = self._pl(repo, "add", "feat-b")
        self.assertEqual(lines, ["submodule lib: no copy to take it from, git fetches it from %s" % self.url])
        self._offline()
        lines, err = self._pl(repo, "add", "feat-a")
        trees = Path(str(repo) + "-wt")
        self.assertEqual(len(lines), 1)
        self.assertTrue(os.path.samefile(lines[0].partition("taken from ")[2], str(trees / "feat-b" / "lib")))
        self.assertEqual(err, "")
        self.assertEqual((trees / "feat-a" / "lib" / "f.txt").read_text(encoding="utf-8"), "libsrc")

    def test_bl197_t3_remove_goes_only_when_the_submodule_holds_nothing_of_its_own(self):
        repo = self._project()
        self._pl(repo, "add", "feat-a")
        tree = Path(str(repo) + "-wt") / "feat-a"
        lib = tree / "lib"
        _change(lib, "mine")
        _git("config", "submodule.lib.ignore", "all", cwd=str(repo))
        _lines, err = self._pl(repo, "remove", "feat-a", code=2)
        self.assertIn("worktree feat-a has changes", err)
        _git("config", "--unset", "submodule.lib.ignore", cwd=str(repo))
        _git("commit", "-q", "-a", "-m", "my lib", cwd=str(tree))
        _lines, err = self._pl(repo, "remove", "feat-a", code=1)
        self.assertIn("submodule lib of", err)
        self.assertIn("holds a stash or a commit that no remote has", err)
        self.assertTrue((lib / "f.txt").is_file())
        _git("push", "-q", "origin", "HEAD:refs/heads/mine", cwd=str(lib))
        (lib / "f.txt").write_text("later", encoding="utf-8")
        _git("stash", "-q", cwd=str(lib))
        self._pl(repo, "remove", "feat-a", code=1)
        _git("stash", "drop", "-q", cwd=str(lib))
        self._pl(repo, "remove", "feat-a")
        self.assertFalse(tree.exists())
        self.assertEqual(_out(repo, "branch", "--list", "feat-a"), "feat-a")

    def test_bl197_t4_the_same_on_a_host(self):
        repo = self._project()
        self._offline()
        root = str(repo.parent / "root")
        os.makedirs(root)
        _pack(root, "windows" if os.name == "nt" else "linux", member_path=repo.as_posix())
        with mock.patch("packleader.remote_git.run_git", lambda _host, folder, *args: worktree._git(folder, *args)), \
                mock.patch("packleader.remote_git.mkdir", return_value=("", "")), \
                mock.patch("packleader.remote_git.write_ignore", return_value=("", "")):
            code, out, err = _cap_call(worktree.add, root, "feat-a", "app")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("submodule lib: taken from %s/.git/modules/lib\n" % repo.as_posix(), out)
            code, _text, err = _cap_call(worktree.remove, root, "feat-a", "app")
            self.assertEqual((code, err), (0, ""))
        self.assertFalse(Path(str(repo) + "-wt", "feat-a").exists())

    def test_bl197_t5_a_git_call_that_fails_stops_the_removal(self):
        def broken(folder, *args):
            if args[0] == "config":
                return ("submodule.lib.path lib", "") if Path(folder).name == "tree" else (None, "none")
            return (None, "no answer")

        self.assertEqual(worktree._only_here(broken, Path("tree")), ["lib"])


if __name__ == "__main__":
    unittest.main()
