"""`pl verify` static checks over one implement round (B5b-2, audit/39)."""

import contextlib
import io
import os
import subprocess
import unittest
from pathlib import Path

from packleader import cli
from packleader.pipeline import state
from tests.support import temp_dir


def _run(argv):
    """Run the CLI with captured output; return (code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _git(repo, *args):
    """Run git in `repo`; raise on failure; return stdout text."""
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **extra,
    )
    if proc.returncode != 0:
        raise AssertionError(
            "git %s failed: %s"
            % (
                " ".join(args),
                proc.stderr.decode("utf-8", errors="replace"),
            )
        )
    return proc.stdout.decode("utf-8", errors="replace")


APP_TOML = """\
version = "0.0.1"
schema = 1
product = "demo"

[members.app]
role = "app"
base = "main"
"""


def _write_config(root, verify_extra=""):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    (pack_dir / "product.toml").write_text(
        APP_TOML + verify_extra, encoding="utf-8", newline="\n"
    )


def _open_round(tmp, brief_text="brief\n", report_text=None, implement=True):
    """Make a root, a git repo worktree and a batch with one round."""
    root = Path(tmp) / "root"
    repo = Path(tmp) / "wt"
    batch = Path(tmp) / "batch"
    root.mkdir()
    repo.mkdir()
    batch.mkdir()
    _write_config(root)
    _git(repo, "init")
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "config", "user.email", "verify@example.com")
    _git(repo, "config", "user.name", "Verify")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-m", "base")
    base_sha = _git(repo, "rev-parse", "HEAD").strip()
    data = state.load(str(batch))
    n = state.add_round(
        data, "app", brief="brief.md", brief_sha1="x",
        worktree=str(repo), branch="wt", base_sha=base_sha,
    )
    state.set_step(
        data, "app", n, "put",
        dest=".packleader/run/brief_app_r%d.md" % n,
    )
    if implement:
        state.set_step(data, "app", n, "implement")
    state.save(str(batch), data)
    state.write_tracker(str(batch), data)
    run_dir = repo / ".packleader" / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / ".gitignore").write_text("*\n", encoding="utf-8", newline="\n")
    (run_dir / ("brief_app_r%d.md" % n)).write_text(
        brief_text, encoding="utf-8", newline="\n"
    )
    if report_text is not None:
        (run_dir / ("report_app_r%d.md" % n)).write_text(
            report_text, encoding="utf-8", newline="\n"
        )
    return {
        "root": str(root), "repo": repo, "batch": str(batch), "n": n,
    }


def _verify(ctx):
    return _run(["verify", ctx["batch"], "--root", ctx["root"]])


def _add_test_file(repo):
    test_file = repo / "tests" / "test_a.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(
        "def test_alpha():\n    assert True\n", encoding="utf-8", newline="\n"
    )


class VerifyOkTest(unittest.TestCase):
    def test_b5b2_t1_clean_ok_round(self):
        with temp_dir(prefix="pl-test-verify-t1-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 do the thing\n",
                report_text="Implemented; test_alpha passes.\n",
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertIn("2 files", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)
            data = state.load(ctx["batch"])
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(rnd["steps"]["verify"]["outcome"], "ok")


class VerifyReportTest(unittest.TestCase):
    def test_b5b2_t2_missing_report(self):
        with temp_dir(prefix="pl-test-verify-t2-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 do the thing\n",
                report_text=None,
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL report .packleader/run/report_app_r1.md"
                " is missing or empty",
                out,
            )

    def test_b5b2_t3_no_test_file_changed(self):
        with temp_dir(prefix="pl-test-verify-t3-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n",
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL brief has test bullets but no test file changed", out
            )


class VerifyNamesTest(unittest.TestCase):
    def test_b5b2_t4_unknown_name_reported(self):
        with temp_dir(prefix="pl-test-verify-t4-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="brief\n",
                report_text="test_alpha and test_beta pass\n",
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            test_file = ctx["repo"] / "tests" / "test_a.py"
            test_file.parent.mkdir(parents=True, exist_ok=True)
            test_file.write_text(
                "def test_alpha():\n    assert True\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            fails = [
                line for line in out.splitlines()
                if line.startswith("FAIL ")
            ]
            self.assertEqual(
                fails,
                [
                    "FAIL report names test_beta,"
                    " which no changed test file contains"
                ],
            )

    def test_b5b2_t4b_file_and_module_names_ignored(self):
        with temp_dir(prefix="pl-test-verify-t4b-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="brief\n",
                report_text=(
                    "see tests/test_a.py and tests.test_a.Case;"
                    " test_alpha passes\n"
                ),
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertTrue(out.endswith("verify: ok\n"), out)

    def test_b5b2_t4c_plus_plus_line_counted(self):
        with temp_dir(prefix="pl-test-verify-t4c-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            _write_config(
                ctx["root"], '[verify]\nflag_keywords = ["++i"]\n'
            )
            (ctx["repo"] / "a.py").write_bytes(b"x = 1\n++i\r\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn("verify app r1: 1 files, +1 -0", out)
            self.assertIn("FAIL a.py: added line ends with CR", out)
            self.assertIn("FLAG a.py: ++i", out)


class VerifyEolTest(unittest.TestCase):
    def test_b5b2_t5_cr_then_eol_off(self):
        with temp_dir(prefix="pl-test-verify-t5-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            (ctx["repo"] / "a.py").write_bytes(b"x = 1\r\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn("FAIL a.py: added line ends with CR", out)
            _write_config(ctx["root"], '[verify]\neol = "off"\n')
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertTrue(out.endswith("verify: ok\n"), out)


class VerifyUntrackedTest(unittest.TestCase):
    def test_b5b2_t6_untracked_and_binary(self):
        with temp_dir(prefix="pl-test-verify-t6-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 add a test\n",
                report_text="test_new passes\n",
            )
            repo = ctx["repo"]
            test_file = repo / "tests" / "test_new.py"
            test_file.parent.mkdir(parents=True, exist_ok=True)
            test_file.write_text(
                "def test_new():\n    assert True\n", encoding="utf-8", newline="\n"
            )
            (repo / "blob.bin").write_bytes(b"\x00\x01\x02binary\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertIn("verify app r1: 2 files, +2 -0", out)
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(step["outcome"], "ok")
            self.assertEqual(
                step["stat"], {"files": 2, "added": 2, "removed": 0}
            )


class VerifyFlagsTest(unittest.TestCase):
    def test_b5b2_t7_flag_keyword(self):
        with temp_dir(prefix="pl-test-verify-t7-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            _write_config(
                ctx["root"], '[verify]\nflag_keywords = ["Token"]\n'
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 1\nauth_token = 1\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertIn("FLAG a.py: Token", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)


class VerifyRoundsTest(unittest.TestCase):
    def test_b5b2_t8_refusal_and_replace(self):
        with temp_dir(prefix="pl-test-verify-t8-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text=None,
                implement=False,
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 2)
            self.assertIn(
                "round 1 of app has no implement;"
                " run pl implement first",
                err,
            )
            data = state.load(ctx["batch"])
            state.set_step(data, "app", 1, "implement")
            state.save(ctx["batch"], data)
            state.write_tracker(ctx["batch"], data)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn("is missing or empty", out)
            (ctx["repo"] / ".packleader" / "run"
             / "report_app_r1.md").write_text("done\n", encoding="utf-8", newline="\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(step["outcome"], "ok")
            self.assertEqual(step["findings"], [])


class VerifyCliTest(unittest.TestCase):
    def test_b5b2_t9_cli_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["verify", "--help"])
        self.assertEqual(raised.exception.code, 0)
        text = out.getvalue()
        self.assertIn("--member", text)
        self.assertIn("--round", text)


if __name__ == "__main__":
    unittest.main()
