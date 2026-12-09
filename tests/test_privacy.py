"""Privacy check modes (Do 1, tests T1-T6)."""

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def _script(name):
    path = Path(__file__).resolve().parent.parent / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location("b1b_" + name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


privacy_check = _script("privacy_check")


def _repo(tmp):
    root = Path(tmp)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    subprocess.run(
        ["git", "config", "user.email", "t@example.com"], cwd=root, check=True
    )
    return root


def _commit(root, message):
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=root, check=True)


def _run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = privacy_check.main(argv)
    return code, out.getvalue(), err.getvalue()


class TrackedTest(unittest.TestCase):
    def test_b1b_t1_tracked_finds_term(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("hello bluefox\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("# comment\nBlueFox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 1)
        self.assertIn("notes.txt:1: denylist entry #2 matched", out)
        self.assertNotIn("bluefox", out.lower())


class DenylistTest(unittest.TestCase):
    def test_b1b_t2_missing_denylist_refuses(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_DENYLIST", None)
            code, out, err = _run_main(["--tracked"])
        self.assertEqual(code, 2)
        self.assertIn("refusing to pass", err)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("# nothing\n# here\n", encoding="utf-8")
            with mock.patch.dict(os.environ):
                os.environ.pop("PACKLEADER_DENYLIST", None)
                code, out, err = _run_main(
                    ["--denylist", str(deny), "--tracked"]
                )
        self.assertEqual(code, 2)
        self.assertIn("refusing to pass", err)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("re:(\n", encoding="utf-8")
            with mock.patch.dict(os.environ):
                os.environ.pop("PACKLEADER_DENYLIST", None)
                code, out, err = _run_main(
                    ["--denylist", str(deny), "--tracked"]
                )
        self.assertEqual(code, 2)
        self.assertIn("invalid regex", err)


class BinaryAndPathTest(unittest.TestCase):
    def test_b1b_t3_binary_skipped_and_path_hidden(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "a.bin").write_bytes(b"\x00binary bluefox bytes\n")
            (root / "bluefox.md").write_text("x bluefox\n", encoding="utf-8")
            _commit(root, "add files")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("re:blue\\s*fox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 1)
        self.assertIn("item #2: denylist entry #1 matched (path)", out)
        self.assertIn("item #2:1: denylist entry #1 matched", out)
        self.assertNotIn("bluefox", out.lower())
        self.assertNotIn("a.bin", out)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "a.bin").write_bytes(b"\x00binary bluefox bytes\n")
            _commit(root, "add binary")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("re:blue\\s*fox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 0)
        self.assertIn("privacy check: ok (", out)
        self.assertIn("1 binary skipped", out)


class StagedTest(unittest.TestCase):
    def test_b1b_t4_staged_finds_term(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "note.txt").write_text("bluefox\n", encoding="utf-8")
            subprocess.run(["git", "add", "note.txt"], cwd=root, check=True)
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--staged"]
            )
        self.assertEqual(code, 1)
        self.assertIn("staged note.txt:1: denylist entry #1 matched", out)


class HistoryTest(unittest.TestCase):
    def test_b1b_t5_history_finds_old_hits(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            subprocess.run(
                ["git", "config", "user.email", "bluefox@example.com"],
                cwd=root,
                check=True,
            )
            (root / "gone.txt").write_text("hello bluefox\n", encoding="utf-8")
            _commit(root, "add bluefox file")
            subprocess.run(["git", "rm", "-q", "gone.txt"], cwd=root, check=True)
            _commit(root, "drop the file")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--history"]
            )
        self.assertEqual(code, 1)
        self.assertRegex(out, r"commit [0-9a-f]{7} message:1: denylist entry #1 matched")
        self.assertRegex(out, r"blob [0-9a-f]{7} gone\.txt:1: denylist entry #1 matched")
        self.assertRegex(out, r"commit [0-9a-f]{7} author: denylist entry #1 matched")
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "clean.txt").write_text("hello world\n", encoding="utf-8")
            _commit(root, "add clean file")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--history"]
            )
        self.assertEqual(code, 0)
        self.assertIn("privacy check: ok (", out)


class MessageAndRepoTest(unittest.TestCase):
    def test_b1b_t6_message_mode_and_repo_check(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            msg = Path(tmp) / "msg.txt"
            msg.write_text("fix bluefox\n", encoding="utf-8")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                [
                    "--repo",
                    str(root),
                    "--denylist",
                    str(deny),
                    "--message",
                    str(msg),
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("message:1: denylist entry #1 matched", out)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", tmp, "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 2)
        self.assertIn("not a git repository", err)


class GitFailClosedTest(unittest.TestCase):
    def test_b1b_t19_git_failure_fails_closed(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("hello world\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            real_git = privacy_check._git

            def failing_ls_files(repo, *args):
                if args[:1] == ("ls-files",):
                    return subprocess.CompletedProcess(
                        args=[], returncode=128, stdout=b"", stderr=b"fatal"
                    )
                return real_git(repo, *args)

            with mock.patch.object(
                privacy_check, "_git", side_effect=failing_ls_files
            ):
                code, out, err = _run_main(
                    ["--repo", str(root), "--denylist", str(deny), "--tracked"]
                )
        self.assertEqual(code, 2)
        self.assertIn(
            "privacy check: git ls-files failed (exit 128)", err
        )
        self.assertNotIn("privacy check: ok", out)

        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("hello world\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            real_git = privacy_check._git

            def failing_rev_list(repo, *args):
                if args[:1] == ("rev-list",):
                    return subprocess.CompletedProcess(
                        args=[], returncode=128, stdout=b"", stderr=b"fatal"
                    )
                return real_git(repo, *args)

            with mock.patch.object(
                privacy_check, "_git", side_effect=failing_rev_list
            ):
                code, out, err = _run_main(
                    ["--repo", str(root), "--denylist", str(deny), "--history"]
                )
        self.assertEqual(code, 2)
        self.assertIn(
            "privacy check: git rev-list failed (exit 128)", err
        )
        self.assertNotIn("privacy check: ok", out)


class DenylistStripTest(unittest.TestCase):
    def test_b1b_t20_surrounding_spaces_stripped(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("x bluefox\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("  bluefox  \n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 1)
        self.assertIn("notes.txt:1: denylist entry #1 matched", out)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("hello world\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("  # bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 2)
        self.assertIn("refusing to pass", err)


class DenylistEncodingTest(unittest.TestCase):
    def test_b1b_t22_denylist_encoding(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("x bluefox\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("\ufeffbluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "notes.txt:1: denylist entry #1 matched", out
            )
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("x bluefox\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-16")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "notes.txt:1: denylist entry #1 matched", out
            )
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            deny = Path(tmp) / "denylist.txt"
            deny.write_bytes(b"\xff\xff\xff")
            code, out, err = _run_main(
                ["--repo", tmp, "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 2)
            self.assertIn("denylist is not UTF-8 or UTF-16", err)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("re:   \n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", tmp, "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 2)
            self.assertIn("denylist line 1: empty regex", err)


class Utf16ContentTest(unittest.TestCase):
    def test_b1b_t23_utf16_content_scanned(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "ps.txt").write_text("x bluefox", encoding="utf-16")
            _commit(root, "add ps")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 1)
            self.assertIn("ps.txt:1: denylist entry #1 matched", out)
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--history"]
            )
            self.assertEqual(code, 1)
            self.assertRegex(
                out, r"blob [0-9a-f]{7} ps\.txt:1: denylist entry #1 matched"
            )
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "a.bin").write_bytes(b"\x00bluefox")
            _commit(root, "add binary")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 0)
            self.assertIn("1 binary skipped", out)


class TrackedMissingFallbackTest(unittest.TestCase):
    def test_b1b_t24_tracked_missing_falls_back_to_index(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("x bluefox\n", encoding="utf-8")
            _commit(root, "add notes")
            (root / "notes.txt").unlink()
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "notes.txt:1: denylist entry #1 matched", out
            )


class StagedIndexGuardTest(unittest.TestCase):
    def test_b1b_t25_staged_reads_index(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "note.txt").write_text("bluefox\n", encoding="utf-8")
            subprocess.run(["git", "add", "note.txt"], cwd=root, check=True)
            (root / "note.txt").write_text("clean\n", encoding="utf-8")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("bluefox\n", encoding="utf-8")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--staged"]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "staged note.txt:1: denylist entry #1 matched", out
            )


class Utf32DenylistTest(unittest.TestCase):
    def test_b2_t9_utf32_denylist(self):
        payloads = (
            "bluefox\n".encode("utf-32"),
            b"\x00\x00\xfe\xff" + "bluefox\n".encode("utf-32-be"),
        )
        for payload in payloads:
            with tempfile.TemporaryDirectory(prefix="pl-test-privacy-t9-") as tmp:
                root = Path(tmp) / "repo"
                root.mkdir(parents=True, exist_ok=True)
                root = _repo(root)
                (root / "notes.txt").write_text("x bluefox\n", encoding="utf-8")
                _commit(root, "add notes")
                deny = Path(tmp) / "denylist.txt"
                deny.write_bytes(payload)
                code, out, err = _run_main(
                    ["--repo", str(root), "--denylist", str(deny), "--tracked"]
                )
            self.assertEqual(code, 1)
            self.assertIn("notes.txt:1: denylist entry #1 matched", out)


class Bl19Test(unittest.TestCase):
    def test_bl19_t1_empty_matching_regex(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "notes.txt").write_text("hello world\n", encoding="utf-8")
            _commit(root, "add notes")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("re:a*\n", encoding="utf-8", newline="\n")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 2)
        self.assertIn("regex matches the empty string", err)

    def test_bl19_t2_tracked_from_subdir(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "sub").mkdir(parents=True, exist_ok=True)
            (root / "sub" / "a.txt").write_text("clean\n", encoding="utf-8")
            (root / "top.txt").write_text("hello zebrafox\n", encoding="utf-8")
            _commit(root, "add files")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("zebrafox\n", encoding="utf-8", newline="\n")
            code, out, err = _run_main(
                [
                    "--repo",
                    str(root / "sub"),
                    "--denylist",
                    str(deny),
                    "--tracked",
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("top.txt:1:", out)

    def test_bl19_t3_gitlink_not_counted(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "a.txt").write_text("hello world\n", encoding="utf-8")
            _commit(root, "add file")
            head = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=root,
                check=True,
                stdout=subprocess.PIPE,
                text=True,
            ).stdout.strip()
            subprocess.run(
                [
                    "git",
                    "update-index",
                    "--add",
                    "--cacheinfo",
                    "160000,%s,mod" % head,
                ],
                cwd=root,
                check=True,
            )
            (root / "mod").mkdir(parents=True, exist_ok=True)
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("zebrafox\n", encoding="utf-8", newline="\n")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 0)
        self.assertIn("1 items scanned", out)

    def test_bl19_t4_utf16_without_bom(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "le.txt").write_bytes(
                "hello zebrafox\n".encode("utf-16-le")
            )
            _commit(root, "add le file")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("zebrafox\n", encoding="utf-8", newline="\n")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 1)
        self.assertIn("le.txt:1:", out)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "be.txt").write_bytes(
                "hello zebrafox\n".encode("utf-16-be")
            )
            _commit(root, "add be file")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("zebrafox\n", encoding="utf-8", newline="\n")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 1)
        self.assertIn("be.txt:1:", out)
        with tempfile.TemporaryDirectory(prefix="pl-test-privacy-") as tmp:
            root = Path(tmp) / "repo"
            root.mkdir(parents=True, exist_ok=True)
            root = _repo(root)
            (root / "raw.bin").write_bytes(b"\x00\x01\x02\x03" * 100)
            _commit(root, "add binary")
            deny = Path(tmp) / "denylist.txt"
            deny.write_text("zebrafox\n", encoding="utf-8", newline="\n")
            code, out, err = _run_main(
                ["--repo", str(root), "--denylist", str(deny), "--tracked"]
            )
        self.assertEqual(code, 0)
        self.assertIn("1 binary skipped", out)


if __name__ == "__main__":
    unittest.main()
