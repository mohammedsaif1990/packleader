"""BL-141d: judge gate/cites read cites from the git root by default."""

import contextlib
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_judge_gate import _run_cli, _write_repo


@contextlib.contextmanager
def _cwd(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def _repo(tmp):
    subprocess.run(
        ["git", "init"],
        cwd=tmp,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _write_repo(tmp)
    subprocess.run(
        ["git", "add", "."],
        cwd=tmp,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    sub = os.path.join(tmp, "sub")
    os.makedirs(sub, exist_ok=True)
    return sub


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class CitesDefaultRootTest(unittest.TestCase):
    def test_t1_cites_from_subfolder_finds_repo_file(self):
        with temp_dir(prefix="pl-test-141d-") as tmp:
            sub = _repo(tmp)
            _write_text(os.path.join(sub, "refs.md"), "pkg/a.txt:2\n")
            with _cwd(sub):
                code, out, err = _run_cli(["judge", "cites", "refs.md"])
            self.assertEqual(code, 0)

    def test_t4_given_root_still_wins(self):
        with temp_dir(prefix="pl-test-141d-") as tmp:
            sub = _repo(tmp)
            _write_text(os.path.join(sub, "refs.md"), "pkg/a.txt:2\n")
            with temp_dir(prefix="pl-test-141d-other-") as other:
                with _cwd(sub):
                    code, out, err = _run_cli(
                        ["judge", "cites", "refs.md", "--root", other]
                    )
            self.assertEqual(code, 1)

    def test_t5_outside_repo_current_dir_is_root(self):
        with temp_dir(prefix="pl-test-141d-plain-") as tmp:
            _write_text(os.path.join(tmp, "sample.txt"), "a\nb\nc\n")
            _write_text(os.path.join(tmp, "refs.md"), "sample.txt:2\n")
            with _cwd(tmp):
                code, out, err = _run_cli(["judge", "cites", "refs.md"])
            self.assertEqual(code, 0)


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class GateDefaultRootTest(unittest.TestCase):
    def test_t2_gate_from_subfolder_has_no_not_found(self):
        with temp_dir(prefix="pl-test-141d-") as tmp:
            sub = _repo(tmp)
            _write_text(os.path.join(sub, "refs.md"), "pkg/a.txt:2\n")
            with _cwd(sub):
                code, out, err = _run_cli(["judge", "gate", "refs.md"])
            text = out + err
            for line in text.splitlines():
                self.assertNotIn("not found", line)


@unittest.skipIf(shutil.which("git") is None, "git is not available")
class DefaultRootUnitTest(unittest.TestCase):
    def test_t3_default_root_is_git_top_level(self):
        with temp_dir(prefix="pl-test-141d-") as tmp:
            sub = _repo(tmp)
            with _cwd(sub):
                root = cites.default_root()
            self.assertEqual(os.path.realpath(root), os.path.realpath(tmp))
        with temp_dir(prefix="pl-test-141d-plain-") as plain:
            with _cwd(plain):
                self.assertEqual(cites.default_root(), ".")


if __name__ == "__main__":
    unittest.main()
