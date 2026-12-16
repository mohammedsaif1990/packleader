"""BL-104: the judge reads the member's own repository or refuses."""

import contextlib
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import config
from packleader.agents.template import RunResult
from packleader.product import Product
from tests.support import temp_dir
from tests.test_config import _minimal_data
from tests.test_judge_run import (
    PASS_RAW,
    _clean_doc,
    _git,
    _run_cli,
    _write_repo,
    needs_git,
)


@contextlib.contextmanager
def _cwd(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def _head(repo):
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        universal_newlines=True,
    )
    return proc.stdout.strip()[:12]


def _commit(repo):
    _git("init", cwd=repo)
    _git("add", ".", cwd=repo)
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "init",
        cwd=repo,
    )


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _product_toml(code_posix, member_lines, hosts):
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
    ]
    if hosts:
        lines += [
            "[hosts.box]",
            'ssh = "box"',
            'os = "linux"',
            'work_root = "/srv"',
            "",
        ]
    lines += ['[members.app]', 'role = "api"', 'base = "main"']
    for item in member_lines:
        lines.append(item.replace("<code_posix>", code_posix))
    lines += ["", "[judge]", 'rules = ["rules.md"]', ""]
    return "\n".join(lines)


def _layout(tmp, member_lines, hosts=False):
    code = os.path.join(tmp, "code")
    os.makedirs(code, exist_ok=True)
    _write_text(os.path.join(code, "lib.txt"), "one\n")
    _commit(code)
    code_posix = Path(code).as_posix()
    brain = os.path.join(tmp, "brain")
    os.makedirs(os.path.join(brain, ".packleader"), exist_ok=True)
    _write_text(
        os.path.join(brain, ".packleader", "product.toml"),
        _product_toml(code_posix, member_lines, hosts),
    )
    _write_text(os.path.join(brain, "rules.md"), "stdlib only\n")
    _write_text(os.path.join(brain, "doc.md"), _clean_doc())
    _write_text(os.path.join(brain, "doc2.md"), _clean_doc())
    _write_text(
        os.path.join(brain, "source.md"), "the source asks for one item\n"
    )
    _write_text(os.path.join(brain, "brain.txt"), "b\n")
    _commit(brain)
    _git(
        "remote", "add", "origin", "git@example.com:team/brain.git", cwd=brain
    )
    return {
        "brain": brain,
        "code": code,
        "doc": os.path.join(brain, "doc.md"),
        "doc2": os.path.join(brain, "doc2.md"),
        "source": os.path.join(brain, "source.md"),
        "code_posix": code_posix,
    }


def _judge(paths, doc, root):
    with mock.patch(
        "packleader.agents.template.run_and_wait",
        return_value=RunResult("j1", "DONE", 0, 1.0, False),
    ) as first, mock.patch(
        "packleader.jobs.output", return_value=PASS_RAW
    ):
        code, out, err = _run_cli(
            ["judge", "run", doc, "--source", paths["source"], "--root", root]
        )
    return (code, out, err, first)


@needs_git
class RelativeRootTest(unittest.TestCase):
    def test_bl104_t1_relative_root_reads_member_repo(self):
        with temp_dir(prefix="pl-test-bl104-") as tmp:
            paths = _layout(tmp, ['path = "<code_posix>"'])
            code = paths["code"]
            brain = paths["brain"]
            head = _head(code)
            with _cwd(brain):
                code0, out, err, _first = _judge(paths, paths["doc"], ".")
                self.assertEqual(code0, 0)
                self.assertIn(
                    "judging member app in %s (path) at HEAD (%s)"
                    % (os.path.abspath(code), head),
                    out.splitlines(),
                )
                self.assertEqual(
                    os.listdir(
                        os.path.join(brain, ".packleader", "judge", "wt")
                    ),
                    ["app-" + head],
                )
                self.assertTrue(
                    os.path.exists(
                        os.path.join(
                            brain,
                            ".packleader",
                            "judge",
                            "wt",
                            "app-" + head,
                            "lib.txt",
                        )
                    )
                )
                self.assertFalse(
                    os.path.exists(os.path.join(code, ".packleader"))
                )
                code1, _out1, _err1, _f1 = _judge(paths, paths["doc2"], ".")
                self.assertEqual(code1, 0)
                self.assertEqual(
                    os.listdir(
                        os.path.join(brain, ".packleader", "judge", "wt")
                    ),
                    ["app-" + head],
                )


@needs_git
class JudgePathRemoteHostTest(unittest.TestCase):
    def test_bl104_t2_judge_path_for_remote_host_member(self):
        with temp_dir(prefix="pl-test-bl104-") as tmp:
            paths = _layout(
                tmp,
                [
                    'path = "/srv/app"',
                    'host = "box"',
                    'judge_path = "<code_posix>"',
                ],
                hosts=True,
            )
            code = paths["code"]
            brain = paths["brain"]
            head = _head(code)
            code0, out, err, _first = _judge(paths, paths["doc"], brain)
            self.assertEqual(code0, 0)
            self.assertIn(
                "judging member app in %s (judge_path) at HEAD (%s)"
                % (os.path.abspath(code), head),
                out.splitlines(),
            )
            self.assertTrue(
                os.path.exists(
                    os.path.join(
                        brain,
                        ".packleader",
                        "judge",
                        "wt",
                        "app-" + head,
                        "lib.txt",
                    )
                )
            )
            self.assertNotIn("unknown key", err)


@needs_git
class RelativeJudgePathTest(unittest.TestCase):
    def test_bl104_t3_relative_judge_path_wins_over_path(self):
        with temp_dir(prefix="pl-test-bl104-") as tmp:
            paths = _layout(
                tmp, ['path = "nowhere"', 'judge_path = "../code"']
            )
            code = paths["code"]
            brain = paths["brain"]
            head = _head(code)
            code0, out, _err, _first = _judge(paths, paths["doc"], brain)
            self.assertEqual(code0, 0)
            self.assertIn(
                "judging member app in %s (judge_path) at HEAD (%s)"
                % (os.path.abspath(code), head),
                out.splitlines(),
            )


@needs_git
class RemoteHostRefusedTest(unittest.TestCase):
    def test_bl104_t4_remote_host_member_is_refused(self):
        with temp_dir(prefix="pl-test-bl104-") as tmp:
            paths = _layout(
                tmp, ['path = "/srv/app"', 'host = "box"'], hosts=True
            )
            brain = paths["brain"]
            code0, out, err, first = _judge(paths, paths["doc"], brain)
            self.assertEqual(code0, 2)
            self.assertEqual(out, "")
            self.assertIn(
                "packleader: error: member app is on host box: "
                "set members.app.judge_path to a clone of its repository "
                "on this machine",
                err.splitlines(),
            )
            self.assertFalse(first.called)
            self.assertFalse(
                os.path.exists(os.path.join(brain, ".packleader", "judge"))
            )


@needs_git
class ForeignRemoteRefusedTest(unittest.TestCase):
    def test_bl104_t5_foreign_remote_is_refused(self):
        with temp_dir(prefix="pl-test-bl104-") as tmp:
            paths = _layout(
                tmp, ['remote = "git@example.com:team/app.git"']
            )
            brain = paths["brain"]
            code0, out, err, first = _judge(paths, paths["doc"], brain)
            self.assertEqual(code0, 2)
            self.assertEqual(out, "")
            self.assertIn(
                "packleader: error: member app has no path and its remote "
                "is not a remote of %s: set members.app.path or "
                "members.app.judge_path to its clone on this machine"
                % os.path.abspath(brain),
                err.splitlines(),
            )
            self.assertNotIn("git@example.com", err)
            self.assertFalse(first.called)
            _write_text(
                os.path.join(brain, ".packleader", "product.toml"),
                _product_toml(
                    paths["code_posix"],
                    ['remote = "git@example.com:team/brain.git"'],
                    False,
                ),
            )
            head = _head(brain)
            code1, out1, _err1, _f1 = _judge(paths, paths["doc"], brain)
            self.assertEqual(code1, 0)
            self.assertIn(
                "judging member app in %s (the product root) at HEAD (%s)"
                % (os.path.abspath(brain), head),
                out1.splitlines(),
            )


@needs_git
class RootMemberLineTest(unittest.TestCase):
    def test_bl104_t6_root_member_line_comes_before_the_gate(self):
        with temp_dir(prefix="pl-test-bl104-") as tmp:
            paths = _write_repo(tmp)
            code0, out, _err, _first = _judge(paths, paths["doc"], tmp)
            self.assertEqual(code0, 0)
            lines = out.splitlines()
            expected = (
                "judging member app in %s (the product root) at HEAD (%s)"
                % (os.path.abspath(tmp), _head(tmp))
            )
            self.assertIn(expected, lines)
            self.assertLess(lines.index(expected), lines.index("GATE: ok"))


class ConfigKeyTest(unittest.TestCase):
    def test_bl104_t7_config_key(self):
        for value in ("", "  "):
            data = _minimal_data()
            data["members"]["api"]["judge_path"] = value
            errors, _warnings = config.validate(data)
            self.assertIn(
                "members.api.judge_path: must not be empty", errors
            )
        data = _minimal_data()
        data["members"]["api"]["judge_path"] = 5
        errors, _warnings = config.validate(data)
        self.assertIn(
            "members.api.judge_path: expected str, got int", errors
        )
        self.assertFalse(
            any(
                item.startswith("members.api.judge_path: must not be empty")
                for item in errors
            )
        )
        data = _minimal_data()
        data["members"]["api"]["judge_path"] = "../clone"
        errors, warnings = config.validate(data)
        self.assertEqual(errors, [])
        self.assertFalse(any("judge_path" in item for item in warnings))
        self.assertEqual(
            Product.from_config(data).members["api"].judge_path, "../clone"
        )
        self.assertIsNone(
            Product.from_config(_minimal_data()).members["api"].judge_path
        )


if __name__ == "__main__":
    unittest.main()
