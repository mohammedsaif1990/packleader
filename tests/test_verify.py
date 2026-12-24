"""`pl verify` static checks over one implement round (B5b-2, audit/39)."""

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import fingerprint
from packleader import verify as verify_mod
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


_ALWAYS_FAIL_TEST_CMD = (
    '"%s" -c "import sys; sys.exit(\'1 failed\')" {tests}' % sys.executable
)


def _write_config(root, verify_extra="", test_cmd=_ALWAYS_FAIL_TEST_CMD):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    text = APP_TOML
    if test_cmd is not None:
        text += "test_cmd = %s\n" % json.dumps(test_cmd)
    (pack_dir / "product.toml").write_text(
        text + verify_extra, encoding="utf-8", newline="\n"
    )


def _open_round(
    tmp, brief_text="brief\n", report_text=None, implement=True,
    base_a="x = 1\n",
):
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
    (repo / "a.py").write_text(base_a, encoding="utf-8", newline="\n")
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

    def test_bl59_t4_verify_records_tree(self):
        with temp_dir(prefix="pl-test-verify-bl59-t4-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 do the thing\n",
                report_text="Implemented; test_alpha passes.\n",
            )
            (ctx["repo"] / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            data = state.load(ctx["batch"])
            tree = data["members"]["app"]["rounds"][0]["steps"]["verify"]["tree"]
            self.assertIsInstance(tree, str)
            self.assertEqual(len(tree), 40)
            self.assertRegex(tree, r"\A[0-9a-f]{40}\Z")
            self.assertEqual(
                tree, fingerprint.tree_fingerprint(ctx["repo"])
            )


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


_BASE_F = "def f():\n    return 1\n"
_ROUND_F = "def f():\n    return 2\n"


def _write_script(path, check):
    """Write a script that imports `a` from its cwd and exits 1 unless `check`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "import os\n"
        "import sys\n"
        "sys.path.insert(0, os.getcwd())\n"
        "from a import f\n"
        "print(\"f() =\", repr(f()))\n"
        + "sys.exit(0 if " + check + " else \"1 failed\")\n",
        encoding="utf-8", newline="\n",
    )


def _redbase_paths(tmp):
    return [
        path for path in Path(tmp).iterdir()
        if path.name.startswith(".redbase-")
    ]


def _assert_only_worktree(test, repo):
    text = _git(repo, "worktree", "list", "--porcelain")
    paths = [
        line[len("worktree "):] for line in text.splitlines()
        if line.startswith("worktree ")
    ]
    test.assertEqual(len(paths), 1)
    test.assertEqual(
        os.path.normcase(os.path.normpath(os.path.realpath(paths[0]))),
        os.path.normcase(os.path.normpath(os.path.realpath(str(repo)))),
    )


class Bl56TestClassesTest(unittest.TestCase):
    def test_bl56_t1_test_classes(self):
        self.assertEqual(
            verify_mod._test_classes([
                "src/test/PinLoginUseCaseTest.kt",
                "src/test/PinLoginUseCaseTest.java",
                "tests/test_a.py",
                "tests/.x",
            ]),
            [
                verify_mod._quote_test_arg("*PinLoginUseCaseTest*"),
                verify_mod._quote_test_arg("*test_a*"),
            ],
        )
        self.assertEqual(verify_mod._test_classes(["tests/.x"]), [])

    def test_bl56_t2_expand_test_cmd(self):
        self.assertEqual(
            verify_mod._expand_test_cmd("g {test_classes}", ["a/FooTest.kt"]),
            "g " + verify_mod._quote_test_arg("*FooTest*"),
        )
        paths = ["a/FooTest.kt", "b/BarTest.kt"]
        self.assertEqual(
            verify_mod._expand_test_cmd("g {tests} -- {test_classes}", paths),
            "g " + " ".join(
                verify_mod._quote_test_arg(p) for p in paths
            ) + " -- " + " ".join(verify_mod._test_classes(paths)),
        )
        self.assertEqual(
            verify_mod._expand_test_cmd("g {tests}", paths),
            "g " + " ".join(verify_mod._quote_test_arg(p) for p in paths),
        )
        self.assertIsNone(
            verify_mod._expand_test_cmd("g {test_classes}", ["tests/.x"])
        )


class RedOnBaseTest(unittest.TestCase):
    def test_b5b3_t1_red_ok(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t1-") as tmp:
            test_cmd = '"%s" {tests}' % sys.executable
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _write_script(ctx["repo"] / "tests" / "test_a.py", "f() == 2")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertIn("red-on-base: ok (rc 1)", out)
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(step["red_on_base"], {"rc": 1, "ok": True})

    def test_b5b3_t2_red_fail(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t2-") as tmp:
            test_cmd = '"%s" {tests}' % sys.executable
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _write_script(
                ctx["repo"] / "tests" / "test_a.py", "f() in (1, 2)"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL new tests pass on base (red-on-base rc 0)", out
            )
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertIs(step["red_on_base"]["ok"], False)
            self.assertTrue(
                any(
                    line.startswith("  | ")
                    for line in out.splitlines()
                ),
                out,
            )

    def test_b5b3_t3_cleanup(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t3a-") as tmp:
            test_cmd = '"%s" {tests}' % sys.executable
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _write_script(ctx["repo"] / "tests" / "test_a.py", "f() == 2")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertEqual(_redbase_paths(tmp), [])
            _assert_only_worktree(self, ctx["repo"])
        with temp_dir(prefix="pl-test-verify-b5b3-t3b-") as tmp:
            test_cmd = '"%s" {tests}' % sys.executable
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _write_script(
                ctx["repo"] / "tests" / "test_a.py", "f() in (1, 2)"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertEqual(_redbase_paths(tmp), [])
            _assert_only_worktree(self, ctx["repo"])
        with temp_dir(prefix="pl-test-verify-b5b3-t3c-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            real_popen = subprocess.Popen

            def _fail_popen(cmd, **kwargs):
                if isinstance(cmd, str) and kwargs.get("shell"):
                    raise RuntimeError("boom")
                return real_popen(cmd, **kwargs)

            with mock.patch("subprocess.Popen", side_effect=_fail_popen):
                with self.assertRaises(RuntimeError):
                    _verify(ctx)
            self.assertEqual(_redbase_paths(tmp), [])
            _assert_only_worktree(self, ctx["repo"])

    def test_b5b3_t4_missing_test_cmd(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t4-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=None)
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn("FAIL test_cmd missing for member app", out)

    def test_b5b3_t5_skips(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t5a-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertIn(
                "red-on-base: skipped (no test files changed)", out
            )
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(
                step["red_on_base"], {"skipped": "no test files changed"}
            )
        with temp_dir(prefix="pl-test-verify-b5b3-t5b-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n",
            )
            marker = Path(tmp) / "marker.txt"
            test_cmd = (
                '"%s" -c "open(\'%s\', \'w\').write(\'ran\')" {tests}'
                % (sys.executable, marker.as_posix())
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "red-on-base: skipped (static checks failed)", out
            )
            self.assertFalse(marker.exists())
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(
                step["red_on_base"], {"skipped": "static checks failed"}
            )

    def test_b5b3_t6_no_red(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["verify", "--help"])
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--no-red", out.getvalue())
        with temp_dir(prefix="pl-test-verify-b5b3-t6a-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"], "--no-red"]
            )
            self.assertEqual(code, 0)
            self.assertIn("red-on-base: skipped (--no-red)", out)
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(step["red_on_base"], {"skipped": "--no-red"})
            self.assertEqual(step["outcome"], "ok")
        with temp_dir(prefix="pl-test-verify-b5b3-t6b-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n",
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _run(
                ["verify", ctx["batch"], "--root", ctx["root"], "--no-red"]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL --no-red refused: the brief has test bullets", out
            )

    def test_b5b3_t7_timeout(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t7-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            test_cmd = (
                '"%s" -c "import os, sys, tempfile, time; '
                "os.chdir(tempfile.gettempdir()); time.sleep(5)\" {tests}"
                % sys.executable
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            _add_test_file(ctx["repo"])
            with mock.patch.object(verify_mod, "_RED_TIMEOUT_S", 1):
                code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn("FAIL red-on-base timed out after 1 s", out)
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertIsNone(step["red_on_base"]["rc"])
            self.assertIs(step["red_on_base"]["ok"], False)
            self.assertEqual(_redbase_paths(tmp), [])

    def test_b5b3_t8_space_path(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t8-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            argv_file = Path(tmp) / "argv.txt"
            test_cmd = (
                '"%s" -c "import sys; open(\'%s\', \'w\').write('
                "sys.argv[1]); sys.exit('1 failed')\" {tests}"
                % (sys.executable, argv_file.as_posix())
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            spaced = ctx["repo"] / "tests" / "my test.py"
            spaced.parent.mkdir(parents=True, exist_ok=True)
            spaced.write_text("x = 1\n", encoding="utf-8", newline="\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertEqual(
                argv_file.read_text(encoding="utf-8"), "tests/my test.py"
            )

    def test_b5b3_t9_git_failure(self):
        with temp_dir(prefix="pl-test-verify-b5b3-t9-") as tmp:
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _write_script(ctx["repo"] / "tests" / "test_a.py", "f() == 2")
            real_git_bytes = verify_mod._git_bytes

            def _fail_add(repo, *args):
                if "add" in args:
                    return (None, "boom")
                return real_git_bytes(repo, *args)

            with mock.patch.object(
                verify_mod, "_git_bytes", side_effect=_fail_add
            ):
                code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn("FAIL red-on-base: boom", out)
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(step["outcome"], "fail")
            self.assertEqual(_redbase_paths(tmp), [])
            _assert_only_worktree(self, ctx["repo"])

    def test_bl56_t3_red_on_base_uses_classes(self):
        with temp_dir(prefix="pl-test-verify-bl56-t3-") as tmp:
            test_cmd = '"%s" {test_classes}' % sys.executable
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            _write_script(
                ctx["repo"] / "tests" / "PinTest.py", "f() == 2"
            )
            with mock.patch.object(
                verify_mod, "_run_red", return_value=(1, b"1 failed", False)
            ) as run_red:
                code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertEqual(run_red.call_count, 1)
            cmd = run_red.call_args[0][0]
            self.assertTrue(
                cmd.endswith(verify_mod._quote_test_arg("*PinTest*")), cmd
            )
            self.assertNotIn("PinTest.py", cmd)

    def test_bl56_t4_no_class_name_fails(self):
        with temp_dir(prefix="pl-test-verify-bl56-t4-") as tmp:
            test_cmd = '"%s" {test_classes}' % sys.executable
            ctx = _open_round(
                tmp, brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n", base_a=_BASE_F,
            )
            _write_config(ctx["root"], test_cmd=test_cmd)
            (ctx["repo"] / "a.py").write_text(
                _ROUND_F, encoding="utf-8", newline="\n"
            )
            hidden = ctx["repo"] / "tests" / ".hidden"
            hidden.parent.mkdir(parents=True, exist_ok=True)
            hidden.write_text("x = 1\n", encoding="utf-8", newline="\n")
            with mock.patch.object(
                verify_mod, "_run_red", return_value=(1, b"", False)
            ) as run_red:
                code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL no test class name in the changed test files", out
            )
            self.assertEqual(run_red.call_count, 0)


def _pid_alive(pid):
    """True when the process `pid` is still alive."""
    if os.name == "nt":
        proc = subprocess.run(
            ["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
            capture_output=True, text=True,
        )
        out = proc.stdout or ""
        return str(pid) in out.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _force_kill(pid):
    """Best-effort kill of a leftover test process."""
    if os.name == "nt":
        extra = {}
        flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if flag:
            extra["creationflags"] = flag
        try:
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **extra,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


class RedOnBaseTreeTest(unittest.TestCase):
    def test_bl58_t1_timeout_kills_grandchild_and_cleans_up(self):
        with temp_dir(prefix="pl-test-verify-bl58-t1-") as tmp:
            script = Path(tmp) / "spawn.py"
            pidfile = Path(tmp) / "grandchild.pid"
            script.write_text(
                "import os, subprocess, sys, time\n"
                "p = subprocess.Popen("
                "[sys.executable, "
                "\"-c\", \"import time; time.sleep(300)\"])\n"
                "open(sys.argv[1], \"w\").write(str(p.pid))\n"
                "time.sleep(300)\n",
                encoding="utf-8", newline="\n",
            )
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _write_config(
                ctx["root"],
                test_cmd='"%s" "%s" "%s" {tests}' % (
                    sys.executable, script.as_posix(),
                    pidfile.as_posix(),
                ),
            )
            _add_test_file(ctx["repo"])
            pid = None
            try:
                with mock.patch.object(
                    verify_mod, "_RED_TIMEOUT_S", 10
                ):
                    code, out, err = _verify(ctx)
                self.assertEqual(code, 1)
                self.assertIn(
                    "FAIL red-on-base timed out after 10 s", out
                )
                self.assertEqual(_redbase_paths(tmp), [])
                pid = int(pidfile.read_text(
                    encoding="utf-8").strip())
                deadline = time.monotonic() + 5
                while _pid_alive(pid):
                    if time.monotonic() >= deadline:
                        raise AssertionError(
                            "grandchild %d survived the timeout"
                            % pid
                        )
                    time.sleep(0.1)
            finally:
                if pid is not None:
                    _force_kill(pid)

    def test_bl58_t2_run_red_ok(self):
        with temp_dir(prefix="pl-test-verify-bl58-t2-") as tmp:
            rc, out, timed_out = verify_mod._run_red(
                '"%s" -c "print(7)"' % sys.executable, tmp, 30
            )
            self.assertEqual(rc, 0)
            self.assertIn(b"7", out)
            self.assertIs(timed_out, False)

    def test_bl58_t3_run_red_timeout_partial_output(self):
        with temp_dir(prefix="pl-test-verify-bl58-t3-") as tmp:
            start = time.monotonic()
            rc, out, timed_out = verify_mod._run_red(
                '"%s" -c "import sys, time; print(\'hello\', '
                'flush=True); time.sleep(60)"' % sys.executable,
                tmp, 10,
            )
            elapsed = time.monotonic() - start
            self.assertIsNone(rc)
            self.assertIn(b"hello", out)
            self.assertIs(timed_out, True)
            self.assertLess(elapsed, 45)

    def test_bl58_t4_kill_tree_nt_argv(self):
        with mock.patch.object(
            verify_mod.subprocess, "run"
        ) as fake_run:
            verify_mod._kill_tree_nt(123)
            self.assertEqual(fake_run.call_count, 1)
            self.assertEqual(
                fake_run.call_args[0][0],
                ["taskkill", "/T", "/F", "/PID", "123"],
            )

    def test_bl58_t5_kill_tree_posix_group(self):
        with mock.patch.object(
            verify_mod.os, "killpg", create=True
        ) as fake_killpg:
            verify_mod._kill_tree_posix(123)
            fake_killpg.assert_called_once_with(123, 9)
        with mock.patch.object(
            verify_mod.os, "killpg", create=True,
            side_effect=ProcessLookupError,
        ):
            verify_mod._kill_tree_posix(123)

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_bl58_t6_run_red_new_session_on_posix(self):
        with mock.patch.object(
            verify_mod.subprocess, "Popen"
        ) as fake_popen:
            fake_popen.return_value.communicate.return_value = (
                b"", None
            )
            fake_popen.return_value.returncode = 0
            verify_mod._run_red("echo x", ".", 5)
            self.assertEqual(fake_popen.call_count, 1)
            kwargs = fake_popen.call_args[1]
            self.assertTrue(kwargs.get("start_new_session"))
            self.assertTrue(kwargs.get("shell"))


if __name__ == "__main__":
    unittest.main()
