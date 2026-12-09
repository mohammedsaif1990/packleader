"""`pl worktree add|list|remove` for one local member (B5a-1)."""

import contextlib
import io
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from packleader import cli
from tests.support import temp_dir


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _git(*args, cwd):
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _git_out(*args, cwd):
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        universal_newlines=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.stdout.strip()


def _norm(path):
    text = str(Path(path).resolve()).replace("\\", "/")
    if os.name == "nt":
        text = text.lower()
    return text


def _repo(tmp, members=None, hosts=None):
    repo = Path(tmp) / "my repo"
    repo.mkdir(parents=True, exist_ok=True)
    pack = repo / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    if members is None:
        members = {"app": {"role": "api", "base": "main"}}
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
    ]
    for member_id, table in members.items():
        lines.append("[members.%s]" % member_id)
        for key, value in table.items():
            lines.append('%s = "%s"' % (key, value))
        lines.append("")
    if hosts:
        for host_name, table in hosts.items():
            lines.append("[hosts.%s]" % host_name)
            for key, value in table.items():
                lines.append('%s = "%s"' % (key, value))
            lines.append("")
    (pack / "product.toml").write_text("\n".join(lines), encoding="utf-8")
    (repo / "README.md").write_text("demo\n", encoding="utf-8")
    _git("init", "-b", "main", cwd=str(repo))
    _git("add", ".", cwd=str(repo))
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "init",
        cwd=str(repo),
    )
    return str(repo)


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


@needs_git
class WorktreeTest(unittest.TestCase):
    def test_b5a1_t1_add_from_member_base(self):
        with temp_dir(prefix="pl-test-worktree-") as tmp:
            repo = _repo(tmp)
            code, out, _ = _run_cli(
                ["worktree", "add", "feat-a", "--root", repo]
            )
            self.assertEqual(code, 0)
            wt = str(Path(repo).resolve().parent / "my repo-wt" / "feat-a")
            self.assertIn("worktree %s" % wt, out)
            self.assertTrue(
                any(
                    line.startswith("branch feat-a from main (")
                    for line in out.splitlines()
                )
            )
            self.assertTrue(Path(wt).is_dir())
            self.assertEqual(
                _git_out(
                    "-C", wt, "rev-parse", "--abbrev-ref", "HEAD", cwd=repo
                ),
                "feat-a",
            )
            self.assertEqual(
                (Path(wt) / ".packleader" / "run" / ".gitignore").read_text(
                    encoding="utf-8"
                ),
                "*\n",
            )

    def test_b5a1_t2_list_after_add(self):
        with temp_dir(prefix="pl-test-worktree-") as tmp:
            repo = _repo(tmp)
            code, _, _ = _run_cli(
                ["worktree", "add", "feat-a", "--root", repo]
            )
            self.assertEqual(code, 0)
            code, out, _ = _run_cli(["worktree", "list", "--root", repo])
            self.assertEqual(code, 0)
            lines = [line for line in out.splitlines() if line.strip()]
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("feat-a feat-a "))
            self.assertEqual(
                _norm(lines[0].split(" ", 3)[3]),
                _norm(Path(repo).resolve().parent / "my repo-wt" / "feat-a"),
            )

    def test_b5a1_t3_remove_clean_and_dirty(self):
        with temp_dir(prefix="pl-test-worktree-") as tmp:
            repo = _repo(tmp)
            code, _, _ = _run_cli(
                ["worktree", "add", "feat-a", "--root", repo]
            )
            self.assertEqual(code, 0)
            wt = str(Path(repo).resolve().parent / "my repo-wt" / "feat-a")
            code, out, _ = _run_cli(
                ["worktree", "remove", "feat-a", "--root", repo]
            )
            self.assertEqual(code, 0)
            self.assertIn("branch feat-a kept", out)
            self.assertFalse(Path(wt).exists())
            self.assertEqual(
                _git_out("-C", repo, "branch", "--list", "feat-a", cwd=repo),
                "feat-a",
            )
            code, _, _ = _run_cli(
                ["worktree", "add", "feat-b", "--root", repo]
            )
            self.assertEqual(code, 0)
            wtb = Path(repo).resolve().parent / "my repo-wt" / "feat-b"
            (wtb / "x.txt").write_text("dirty\n", encoding="utf-8")
            code, _, err = _run_cli(
                ["worktree", "remove", "feat-b", "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("has changes", err)
            self.assertTrue(wtb.is_dir())

    def test_b5a1_t4_add_refusals(self):
        with temp_dir(prefix="pl-test-worktree-") as tmp:
            repo = _repo(tmp)
            code, _, _ = _run_cli(
                ["worktree", "add", "feat-a", "--root", repo]
            )
            self.assertEqual(code, 0)
            code, _, err = _run_cli(
                ["worktree", "add", "feat-a", "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("exists", err)
            code, _, err = _run_cli(
                ["worktree", "add", "Bad_Slug", "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("slug must match", err)
            code, _, err = _run_cli(
                ["worktree", "add", "feat-c", "--base", "nope",
                 "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("cannot resolve nope", err)
            _git("branch", "feat-d", cwd=repo)
            code, _, err = _run_cli(
                ["worktree", "add", "feat-d", "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("branch feat-d exists", err)

    def test_b5a1_t5_remote_host_refused(self):
        with temp_dir(prefix="pl-test-worktree-") as tmp:
            repo = _repo(
                tmp,
                members={
                    "app": {"role": "api", "base": "main", "host": "box"}
                },
                hosts={
                    "box": {
                        "ssh": "box.example",
                        "os": "linux",
                        "work_root": "C:/work",
                    }
                },
            )
            code, _, err = _run_cli(
                ["worktree", "add", "feat-e", "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("worktrees on remote hosts come later", err)

    def test_b5a1_t6_two_members_need_flag(self):
        with temp_dir(prefix="pl-test-worktree-") as tmp:
            repo = _repo(
                tmp,
                members={
                    "app": {"role": "api", "base": "main"},
                    "srv": {"role": "api", "base": "main"},
                },
            )
            code, _, err = _run_cli(
                ["worktree", "add", "feat-f", "--root", repo]
            )
            self.assertEqual(code, 2)
            self.assertIn("--member is required", err)
