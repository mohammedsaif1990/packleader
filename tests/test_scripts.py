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
    def test_bl72_t3_ci_fail_fast_off(self):
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("fail-fast: false", text)
        self.assertLess(
            text.index("strategy:"),
            text.index("fail-fast: false"),
        )
        self.assertLess(
            text.index("fail-fast: false"),
            text.index("matrix:"),
        )

    def test_b1b_t9_ci_workflow_content(self):
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        for needle in (
            "windows-latest",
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


class CiMacosOffGateTest(unittest.TestCase):
    def test_macos_runs_outside_the_gate(self):
        workflows = ROOT / ".github" / "workflows"
        ci = (workflows / "ci.yml").read_text(encoding="utf-8")
        release = (workflows / "release.yml").read_text(encoding="utf-8")
        macos = (workflows / "ci-macos.yml").read_text(encoding="utf-8")
        self.assertNotIn("macos", ci)
        self.assertNotIn("macos", release)
        for needle in (
            "runs-on: macos-latest",
            '"3.12"',
            '"3.13"',
            "python -m unittest discover -s tests -v",
            "python scripts/stdlib_check.py",
            "pl --version",
        ):
            self.assertIn(needle, macos)
        self.assertNotIn("secrets.", macos)


class Bl15HookCmdlineTest(unittest.TestCase):
    def test_bl15_hook_cmdline(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-hooks-") as tmp:
            root = _init(tmp)
            result = _run_installer(root)
            self.assertEqual(result.returncode, 0)
            py = sys.executable.replace("\\", "/")
            hooks = root / ".git" / "hooks"
            with open(hooks / "pre-commit", encoding="utf-8", newline="") as f:
                pre = f.read()
            with open(hooks / "commit-msg", encoding="utf-8", newline="") as f:
                msg = f.read()
            self.assertEqual(
                pre,
                "#!/bin/sh\n# packleader privacy hook\n"
                "cd \"$(git rev-parse --show-toplevel)\"\n"
                "\"" + py + "\" scripts/privacy_check.py --staged\n",
            )
            self.assertEqual(
                msg,
                "#!/bin/sh\n# packleader privacy hook\n"
                "cd \"$(git rev-parse --show-toplevel)\"\n"
                "\"" + py + "\" scripts/privacy_check.py --message \"$1\"\n",
            )


class Bl16HalfInstalledTest(unittest.TestCase):
    def test_bl16_half_installed(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-hooks-") as tmp:
            root = _init(tmp)
            first = _run_installer(root)
            self.assertEqual(first.returncode, 0)
            hooks = root / ".git" / "hooks"
            pre_path = hooks / "pre-commit"
            msg_path = hooks / "commit-msg"
            with open(pre_path, encoding="utf-8", newline="") as f:
                installed = f.read()
            pre_path.write_text(
                installed + "# local edit\n", encoding="utf-8", newline="\n"
            )
            msg_path.write_text(
                "#!/bin/sh\necho mine\n", encoding="utf-8", newline="\n"
            )
            with open(pre_path, encoding="utf-8", newline="") as f:
                edited = f.read()
            second = _run_installer(root)
            self.assertEqual(second.returncode, 1)
            self.assertIn(
                "hook exists and is not Packleader's", second.stderr
            )
            self.assertIn("commit-msg", second.stderr)
            with open(msg_path, encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), "#!/bin/sh\necho mine\n")
            with open(pre_path, encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), edited)
            msg_path.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
            third = _run_installer(root)
            self.assertEqual(third.returncode, 1)
            self.assertIn("hook exists and is not Packleader's", third.stderr)
            with open(msg_path, encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), "#!/bin/sh\n")
            with open(pre_path, encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), edited)


class Bl17CiStructureTest(unittest.TestCase):
    def test_bl17_ci_structure(self):
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        test_part, privacy_part = text.split("\n  privacy:\n", 1)
        for needle in (
            "runs-on: ${{ matrix.os }}",
            "os: [ubuntu-latest, windows-latest]",
            'python: ["3.12", "3.13"]',
        ):
            self.assertIn(needle, test_part)
        self.assertNotIn("secrets.", test_part)
        for needle in (
            "runs-on: ubuntu-latest",
            "fetch-depth: 0",
            "env:\n          DENYLIST: ${{ secrets.PACKLEADER_DENYLIST }}",
        ):
            self.assertIn(needle, privacy_part)
        self.assertEqual(text.count("secrets."), 1)
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("run:") or stripped.startswith("- run:"):
                self.assertNotIn("secrets.", line)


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


class Bl19StdlibTest(unittest.TestCase):
    def test_bl19_t5_stdlib_no_files(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-stdlib-") as tmp:
            (Path(tmp) / "notes.txt").write_text(
                "hello zebrafox\n", encoding="utf-8", newline="\n"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = stdlib_check.main([tmp])
        self.assertEqual(code, 1)
        self.assertIn("no .py files found", out.getvalue())


if __name__ == "__main__":
    unittest.main()
