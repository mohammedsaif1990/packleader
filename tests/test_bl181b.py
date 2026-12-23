"""BL-181b: near submodules, test_cmd flag, judge cancel hint."""

import contextlib
import io
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import config
from packleader import verify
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


def _make_source(parent, name):
    repo = Path(parent) / name
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "f.txt").write_text(name, encoding="utf-8")
    _git("init", "-b", "main", cwd=str(repo))
    _git("add", ".", cwd=str(repo))
    _git(
        "-c", "user.email=t@t",
        "-c", "user.name=t",
        "commit", "-q", "-m", "init",
        cwd=str(repo),
    )
    return repo


def _make_main(parent, name="main"):
    repo = Path(parent) / name
    repo.mkdir(parents=True, exist_ok=True)
    pack = repo / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    (pack / "product.toml").write_text(
        'version = "0.0.1"\nschema = 1\nproduct = "demo"\n\n'
        '[members.app]\nrole = "api"\nbase = "main"\n',
        encoding="utf-8",
    )
    (repo / "README.md").write_text("demo\n", encoding="utf-8")
    _git("init", "-b", "main", cwd=str(repo))
    _git("add", ".", cwd=str(repo))
    _git(
        "-c", "user.email=t@t",
        "-c", "user.name=t",
        "commit", "-q", "-m", "init",
        cwd=str(repo),
    )
    return repo


def _add_submodule(repo, url, path):
    _git("submodule", "add", url, path, cwd=str(repo))
    _git("add", ".", cwd=str(repo))
    _git(
        "-c", "user.email=t@t",
        "-c", "user.name=t",
        "commit", "-q", "-m", "add " + path,
        cwd=str(repo),
    )


def _run_add(repo):
    code, out, err = _run_cli(
        ["worktree", "add", "feat-a", "--root", str(repo)]
    )
    assert code == 0
    wt = Path(str(repo) + "-wt") / "feat-a"
    lines = [
        line for line in out.splitlines() if line.startswith("submodule ")
    ]
    return wt, lines, err


def _alternates(repo):
    base = Path(repo) / ".git" / "worktrees" / "feat-a" / "modules"
    found = []
    if not base.is_dir():
        return found
    for path in sorted(base.rglob("alternates")):
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        found.append((str(path), text))
    return found


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")


@needs_git
class NearSubmoduleTest(unittest.TestCase):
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

    def test_t1_a_held_submodule_is_taken_from_the_main_checkout(self):
        with temp_dir(prefix="pl-test-bl181b-t1-") as tmp:
            inner = _make_source(tmp, "inner")
            lib = _make_source(tmp, "libsrc")
            _add_submodule(lib, inner.as_uri(), "deep/inner")
            repo = _make_main(tmp)
            _add_submodule(repo, lib.as_uri(), "third party/lib")
            _git(
                "submodule", "update", "--init", "--recursive",
                cwd=str(repo),
            )
            wt, lines, err = _run_add(repo)
            modules = Path(repo) / ".git" / "modules" / "third party" / "lib"
            self.assertEqual(lines, [
                "submodule third party/lib: taken from %s" % modules,
                "submodule deep/inner: taken from %s"
                % (modules / "modules" / "deep" / "inner"),
            ])
            self.assertEqual(err, "")
            alts = _alternates(repo)
            self.assertEqual(len(alts), 2)
            top_objects = modules / "objects"
            inner_objects = (
                modules / "modules" / "deep" / "inner" / "objects"
            )
            seen = set()
            for _path, text in alts:
                if os.path.samefile(text, str(top_objects)):
                    seen.add("top")
                elif os.path.samefile(text, str(inner_objects)):
                    seen.add("inner")
                else:
                    self.fail("unexpected alternates target: %r" % text)
            self.assertEqual(seen, {"top", "inner"})
            self.assertEqual(
                (wt / "third party" / "lib" / "f.txt").read_text(
                    encoding="utf-8"
                ),
                "libsrc",
            )
            self.assertEqual(
                (
                    wt / "third party" / "lib" / "deep" / "inner" / "f.txt"
                ).read_text(encoding="utf-8"),
                "inner",
            )

    def test_t2_a_submodule_that_is_not_held_is_fetched(self):
        with temp_dir(prefix="pl-test-bl181b-t2-") as tmp:
            lib = _make_source(tmp, "lib")
            origin = _make_main(tmp, name="origin")
            _add_submodule(origin, lib.as_uri(), "lib")
            clone = Path(tmp) / "clone"
            subprocess.run(
                ["git", "clone", "-q", "-b", "main", str(origin), str(clone)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            wt, lines, err = _run_add(clone)
            address = None
            proc = subprocess.run(
                ["git", "-C", str(clone), "config", "--file",
                 ".gitmodules", "--get", "submodule.lib.url"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                universal_newlines=True,
                encoding="utf-8",
                errors="replace",
            )
            address = proc.stdout.strip()
            self.assertEqual(lines, [
                "submodule lib: no copy to take it from, "
                "git fetches it from %s" % address,
            ])
            self.assertEqual(err, "")
            self.assertEqual(_alternates(clone), [])
            self.assertEqual(
                (wt / "lib" / "f.txt").read_text(encoding="utf-8"),
                "lib",
            )

    def test_t3_a_submodule_that_is_not_active_stays_empty(self):
        with temp_dir(prefix="pl-test-bl181b-t3-") as tmp:
            lib = _make_source(tmp, "lib")
            repo = _make_main(tmp)
            _add_submodule(repo, lib.as_uri(), "lib")
            _git("submodule", "update", "--init", cwd=str(repo))
            _git("submodule", "deinit", "-q", "-f", "lib", cwd=str(repo))
            _git("config", "submodule.active", "other", cwd=str(repo))
            wt, lines, err = _run_add(repo)
            self.assertEqual(lines, [])
            self.assertEqual(err, "")
            self.assertTrue((wt / "lib").is_dir())
            self.assertEqual(list((wt / "lib").iterdir()), [])


class TestClassFlagTest(unittest.TestCase):
    def test_t4_each_class_gets_the_flag(self):
        paths = ["a/FooTest.kt", "b/BarTest.kt"]
        foo, bar = verify._test_classes(paths)
        self.assertEqual(
            verify._expand_test_cmd("g {test_classes:--tests}", paths),
            "g --tests %s --tests %s" % (foo, bar),
        )
        self.assertEqual(
            verify._expand_test_cmd("g {test_classes:-t} -q", paths),
            "g -t %s -t %s -q" % (foo, bar),
        )
        self.assertEqual(
            verify._expand_test_cmd("g {test_classes}", paths),
            "g %s %s" % (foo, bar),
        )
        self.assertIsNone(
            verify._expand_test_cmd("g {test_classes:--tests}", ["tests/.x"])
        )


class ConfigFlagTest(unittest.TestCase):
    def test_t5_the_config_takes_a_flag_and_refuses_an_empty_one(self):
        import tomllib

        data = tomllib.loads(
            'version = "0.0.1"\nschema = 1\nproduct = "acme"\n\n'
            '[members.api]\nrole = "api"\nbase = "main"\n'
            'test_cmd = "gradle test {test_classes:--tests}"\n'
        )
        errors, _warnings = config.validate(data)
        self.assertEqual(errors, [])
        data = tomllib.loads(
            'version = "0.0.1"\nschema = 1\nproduct = "acme"\n\n'
            '[members.api]\nrole = "api"\nbase = "main"\n'
            'test_cmd = "gradle test {test_classes:}"\n'
        )
        errors, _warnings = config.validate(data)
        self.assertEqual(
            errors,
            ["members.api.test_cmd: must contain {tests} or {test_classes}"],
        )
        data = tomllib.loads(
            'version = "0.0.1"\nschema = 1\nproduct = "acme"\n\n'
            '[members.api]\nrole = "api"\nbase = "main"\n'
            'test_cmd = "gradle test {test_classes:--tests }"\n'
        )
        errors, _warnings = config.validate(data)
        self.assertEqual(
            errors,
            ["members.api.test_cmd: must contain {tests} or {test_classes}"],
        )


class JudgeStopHintTest(unittest.TestCase):
    def test_t6_the_run_says_how_to_cancel_it(self):
        from unittest import mock as _mock

        from packleader.agents.template import RunResult
        from tests.test_judge_run import PASS_RAW, _run_cli, _write_repo

        with temp_dir(prefix="pl-test-bl181b-t6-") as tmp:
            paths = _write_repo(tmp)

            def fake(root, tpl, form, **kw):
                kw["on_start"]("j9")
                return RunResult("j9", "DONE", 0, 1.0, False)

            with _mock.patch(
                "packleader.agents.template.run_and_wait", side_effect=fake
            ), _mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(
                    [
                        "judge",
                        "run",
                        paths["doc"],
                        "--source",
                        paths["source"],
                        "--root",
                        tmp,
                    ]
                )
            self.assertEqual(code, 0)
            lines = out.splitlines()
            marker = "judge try 1 of at least 3: job j9 started"
            self.assertIn(marker, lines)
            self.assertEqual(
                lines[lines.index(marker) + 1],
                "to cancel it: pl job stop j9",
            )


if __name__ == "__main__":
    unittest.main()
