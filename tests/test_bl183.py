"""BL-183: near submodules on a member's host."""

import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import worktree
from tests.support import temp_dir
from tests.test_bl181b import _add_submodule, _alternates, _git, _make_source, needs_git
from tests.test_remote_worktree import _cap_call, _pack


@needs_git
class RemoteNearSubmoduleTest(unittest.TestCase):
    def setUp(self):
        self._patch = mock.patch.dict(os.environ, {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "protocol.file.allow",
            "GIT_CONFIG_VALUE_0": "always",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        })
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def _add(self, tmp, repo):
        """Add the worktree feat-a of repo as if it stood on a host; return (tree, stdout lines, stderr, git calls)."""
        root = os.path.join(tmp, "root")
        os.makedirs(root)
        _pack(root, "windows" if os.name == "nt" else "linux", member_path=repo.as_posix())
        calls = []

        def run_git(host, folder, *args):
            calls.append((host.ssh,) + args)
            return worktree._git(folder, *args)

        with mock.patch("packleader.remote_git.run_git", run_git), \
                mock.patch("packleader.remote_git.mkdir", return_value=("", "")), \
                mock.patch("packleader.remote_git.write_ignore", return_value=("", "")):
            code, out, err = _cap_call(worktree.add, root, "feat-a", "app")
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines() if line.startswith("submodule ")]
        return Path(str(repo) + "-wt") / "feat-a", lines, err, calls

    def test_t1_a_held_submodule_is_taken_from_the_host(self):
        with temp_dir(prefix="pl-test-bl183-t1-") as tmp:
            inner = _make_source(tmp, "inner")
            lib = _make_source(tmp, "libsrc")
            _add_submodule(lib, inner.as_uri(), "deep/inner")
            app = _make_source(tmp, "app")
            _add_submodule(app, lib.as_uri(), "third party/lib")
            _git("submodule", "update", "--init", "--recursive", cwd=str(app))
            held = app.as_posix() + "/.git/modules/third party/lib"
            tree, lines, err, _calls = self._add(tmp, app)
            self.assertEqual(lines, [
                "submodule third party/lib: taken from %s" % held,
                "submodule deep/inner: taken from %s/modules/deep/inner" % held,
            ])
            self.assertEqual(err, "")
            self.assertEqual(len(_alternates(app)), 2)
            self.assertEqual(
                (tree / "third party" / "lib" / "deep" / "inner" / "f.txt").read_text(encoding="utf-8"),
                "inner",
            )

    def test_t2_a_submodule_that_is_not_held_is_fetched(self):
        with temp_dir(prefix="pl-test-bl183-t2-") as tmp:
            lib = _make_source(tmp, "lib")
            origin = _make_source(tmp, "origin")
            _add_submodule(origin, lib.as_uri(), "lib")
            app = Path(tmp) / "app"
            _git("clone", "-q", "-b", "main", str(origin), str(app), cwd=tmp)
            tree, lines, err, _calls = self._add(tmp, app)
            self.assertEqual(lines, [
                "submodule lib: no copy to take it from, git fetches it from %s" % lib.as_uri(),
            ])
            self.assertEqual(err, "")
            self.assertEqual(_alternates(app), [])
            self.assertEqual(
                (tree / "lib" / "f.txt").read_text(encoding="utf-8"),
                "lib",
            )

    def test_t3_a_repository_without_submodules_asks_the_host_once_more(self):
        with temp_dir(prefix="pl-test-bl183-t3-") as tmp:
            app = _make_source(tmp, "app")
            _tree, lines, err, calls = self._add(tmp, app)
            self.assertEqual(lines, [])
            self.assertEqual(err, "")
            sub_calls = [call for call in calls if len(call) > 1 and call[1] == "submodule"]
            self.assertEqual(sub_calls, [("box", "submodule", "update", "--init", "--recursive")])


if __name__ == "__main__":
    unittest.main()
