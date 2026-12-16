"""Size gate for plans with more than 5 items (BL-54c, round 1)."""

import contextlib
import io
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import config
from packleader.agents.template import RunResult
from packleader.judge import gate
from tests.support import temp_dir
from tests.test_judge_gate import _clean_doc


def _doc_with_steps(count):
    doc = _clean_doc()
    notes = "".join(
        "No test: Do %d because it is prose.\n" % n
        for n in range(2, count + 1)
    )
    steps = "".join(
        "%d. do step %d\n" % (n, n) for n in range(1, count + 1)
    )
    return doc.replace("## Do\n1. do it\n", notes + "## Do\n" + steps)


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


def _write_repo(tmp, two_members=False):
    root = Path(tmp)
    pack = root / ".packleader"
    pack.mkdir(parents=True, exist_ok=True)
    lines = [
        'version = "0.0.1"',
        "schema = 1",
        'product = "demo"',
        "",
        "[members.app]",
        'role = "api"',
        'base = "main"',
        "",
    ]
    if two_members:
        lines += ['[members.srv]', 'role = "api"', 'base = "main"', ""]
    lines += ["[judge]", 'rules = ["rules.md"]', "max_items = 2", ""]
    (pack / "product.toml").write_text("\n".join(lines), encoding="utf-8")
    (root / "rules.md").write_text("stdlib only\n", encoding="utf-8")
    doc = root / "doc.md"
    doc.write_text(_clean_doc(), encoding="utf-8")
    source = root / "source.md"
    source.write_text("the source asks for one item\n", encoding="utf-8")
    _git("init", cwd=tmp)
    _git("add", ".", cwd=tmp)
    _git(
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        "init",
        cwd=tmp,
    )
    return {"doc": str(doc), "source": str(source), "root": tmp}


needs_git = unittest.skipIf(shutil.which("git") is None, "git is not available")

_PASS_RAW = 'note\n{"score": 9, "reason": "clean", "defects": []}\n'


class SizeGateTest(unittest.TestCase):
    def test_bl54c_t1_six_items_fail(self):
        self.assertEqual(
            gate.check(_doc_with_steps(6), ["."]),
            [
                "## Do has 6 items, over the limit of 5 "
                "(pl plan split-check checks the children): split this plan"
            ],
        )
        self.assertTrue(
            gate.check(_doc_with_steps(6), ["."])[0].endswith("split this plan")
        )

    def test_bl54c_t2_five_items_pass(self):
        self.assertEqual(gate.check(_doc_with_steps(5), ["."]), [])

    def test_bl54c_t3_only_do_items_count(self):
        doc_tests = _clean_doc().replace(
            "## Tests\n",
            "## Tests\n1. a\n2. b\n3. c\n4. d\n5. e\n6. f\n",
        )
        self.assertEqual(gate.check(doc_tests, ["."]), [])
        doc_no_do = _clean_doc().replace("## Do\n1. do it\n", "")
        self.assertEqual(gate.check(doc_no_do, ["."]), [])

    def test_bl54c_t4_max_items_argument(self):
        self.assertEqual(gate.check(_doc_with_steps(6), ["."], max_items=6), [])
        self.assertEqual(
            gate.check(_doc_with_steps(3), ["."], max_items=2),
            [
                "## Do has 3 items, over the limit of 2 "
                "(pl plan split-check checks the children): split this plan"
            ],
        )

    def test_bl54c_t5_config_reader_and_validation(self):
        self.assertEqual(config.judge_max_items({}), 5)
        for bad in (True, 0, "3"):
            self.assertEqual(
                config.judge_max_items({"judge": {"max_items": bad}}), 5
            )
        self.assertEqual(
            config.judge_max_items({"judge": {"max_items": 2}}), 2
        )
        errors, _ = config.validate({"judge": {"max_items": 0}})
        self.assertIn(
            "judge.max_items: expected integer 1 or more", errors
        )
        errors, _ = config.validate({"judge": {"max_items": True}})
        self.assertIn(
            "judge.max_items: expected integer 1 or more", errors
        )

    @needs_git
    def test_bl54c_t6_judge_run_uses_product_limit(self):
        with temp_dir(prefix="pl-test-judge-size-") as tmp:
            paths = _write_repo(tmp)
            Path(paths["doc"]).write_text(
                _doc_with_steps(3), encoding="utf-8"
            )
            argv = [
                "judge", "run", paths["doc"],
                "--source", paths["source"], "--root", tmp,
            ]
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=_PASS_RAW
            ):
                code, out, _ = _run_cli(argv)
            self.assertEqual(code, 1)
            lines = out.splitlines(keepends=True)
            self.assertTrue(lines[0].startswith("judging member app in "))
            self.assertEqual(
                "".join(lines[1:]),
                "- ## Do has 3 items, over the limit of 2 "
                "(pl plan split-check checks the children): split this plan\n"
                "GATE: fail 1 problems\n",
            )
            self.assertFalse(
                (
                    Path(tmp) / ".packleader" / "judge" / "doc" / "prompt_t1.md"
                ).exists()
            )

    def test_bl54c_t7_cli_judge_gate_reads_limit(self):
        with temp_dir(prefix="pl-test-judge-size-") as tmp:
            root = Path(tmp)
            pack = root / ".packleader"
            pack.mkdir(parents=True, exist_ok=True)
            (pack / "product.toml").write_text(
                "\n".join(
                    [
                        'version = "0.0.1"',
                        "schema = 1",
                        'product = "demo"',
                        "",
                        "[members.app]",
                        'role = "api"',
                        'base = "main"',
                        "",
                        "[judge]",
                        "max_items = 2",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            doc = root / "doc.md"
            doc.write_text(_doc_with_steps(3), encoding="utf-8")
            code, out, _ = _run_cli(["judge", "gate", str(doc), "--root", tmp])
            self.assertEqual(code, 1)
            self.assertEqual(
                out,
                "- ## Do has 3 items, over the limit of 2 "
                "(pl plan split-check checks the children): split this plan\n"
                "GATE: fail 1 problems\n",
            )

    def test_bl54c_t8_default_limit_without_config(self):
        with temp_dir(prefix="pl-test-judge-size-") as tmp:
            root = Path(tmp)
            for count in (5, 3):
                doc = root / ("doc%d.md" % count)
                doc.write_text(_doc_with_steps(count), encoding="utf-8")
                code, out, _ = _run_cli(
                    ["judge", "gate", str(doc), "--root", tmp]
                )
                self.assertEqual(code, 0)
                self.assertEqual(out, "GATE: ok\n")
        self.assertEqual(gate.check(_clean_doc(), ["."]), [])
