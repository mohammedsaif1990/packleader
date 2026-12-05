"""Hooks installer and CI files (Do 2, Do 3, tests T7-T10)."""

import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def _script(name):
    path = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location("b1b_" + name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


stdlib_check = _script("stdlib_check")


def _init(tmp):
    root = Path(tmp)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    subprocess.run(
        ["git", "config", "user.email", "t@example.com"], cwd=root, check=True
    )
    return root


def _run_installer(repo):
    return subprocess.run(
        [sys.executable, "scripts/install_hooks.py", "--repo", str(repo)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


class InstallHooksTest(unittest.TestCase):
    def test_b1b_t7_hooks_install_and_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-hooks-") as tmp:
            root = _init(tmp)
            first = _run_installer(root)
            self.assertEqual(first.returncode, 0)
            self.assertIn("installed: pre-commit, commit-msg", first.stdout)
            hooks = root / ".git" / "hooks"
            for name in ("pre-commit", "commit-msg"):
                lines = (hooks / name).read_text(encoding="utf-8").splitlines()
                self.assertGreaterEqual(len(lines), 2)
                self.assertEqual(lines[1], "# packleader privacy hook")
            second = _run_installer(root)
            self.assertEqual(second.returncode, 0)
            self.assertIn("installed: pre-commit, commit-msg", second.stdout)


class ForeignHookTest(unittest.TestCase):
    def test_b1b_t8_foreign_hook_refused(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-hooks-") as tmp:
            root = _init(tmp)
            hook = root / ".git" / "hooks" / "pre-commit"
            hook.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
            result = _run_installer(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn(
                "hook exists and is not Packleader's",
                result.stdout + result.stderr,
            )
            self.assertEqual(
                hook.read_text(encoding="utf-8"), "#!/bin/sh\necho mine\n"
            )


class CiWorkflowTest(unittest.TestCase):
    def test_b1b_t9_ci_workflow_content(self):
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        for needle in (
            "windows-latest",
            "macos-latest",
            "ubuntu-latest",
            '"3.12"',
            '"3.13"',
            "python -m unittest discover -s tests -v",
            "python scripts/stdlib_check.py",
            "pl --version",
            "fetch-depth: 0",
            "secrets.PACKLEADER_DENYLIST",
            "--tracked",
            "--history",
        ):
            self.assertIn(needle, text)


class StdlibCheckTest(unittest.TestCase):
    def test_b1b_t10_stdlib_check_flags_third_party(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-stdlib-") as tmp:
            (Path(tmp) / "mod.py").write_text(
                "import json\nimport requests\n", encoding="utf-8"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = stdlib_check.main([tmp])
        self.assertEqual(code, 1)
        self.assertIn("non-stdlib import requests", out.getvalue())
        self.assertNotIn("json", out.getvalue())
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = stdlib_check.main(
                [str(ROOT / "packleader"), str(ROOT / "scripts")]
            )
        self.assertEqual(code, 0)
        self.assertIn("stdlib check: ok", out.getvalue())


class StdlibFailClosedTest(unittest.TestCase):
    def test_b1b_t26_missing_and_unreadable_fail_closed(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-stdlib-") as tmp:
            missing = str(Path(tmp) / "missing")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = stdlib_check.main([missing])
            self.assertEqual(code, 2)
            self.assertIn("no such file or directory", out.getvalue())
        with tempfile.TemporaryDirectory(prefix="pl-test-stdlib-") as tmp:
            (Path(tmp) / "bad.py").write_text(
                "import requests\ndef (", encoding="utf-8"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = stdlib_check.main([tmp])
            self.assertEqual(code, 1)
            self.assertIn("bad.py: cannot check: SyntaxError", out.getvalue())


class Utf8SigTest(unittest.TestCase):
    def test_b2_t9_utf8_sig_ok(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-stdlib-t9-") as tmp:
            (Path(tmp) / "ok.py").write_text(
                chr(0xFEFF) + "import json" + chr(10), encoding="utf-8"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = stdlib_check.main([tmp])
        self.assertEqual(code, 0)
        self.assertIn("stdlib check: ok", out.getvalue())


if __name__ == "__main__":
    unittest.main()
