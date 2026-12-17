"""BL-129b: pl judge run --cite-root reads cites in another repository."""

import os
import unittest
from pathlib import Path
from unittest import mock

from packleader.agents.template import RunResult
from packleader.judge import cites
from tests.support import temp_dir
from tests.test_judge_run import (
    PASS_RAW,
    _clean_doc,
    _run_cli,
    _write_repo,
    needs_git,
)


class CiteRootTest(unittest.TestCase):
    @needs_git
    def test_t1_cite_root_resolves_other_repo(self):
        with temp_dir(prefix="pl-test-bl129b-") as tmp:
            paths = _write_repo(tmp, two_members=True)
            other = os.path.join(tmp, "other")
            os.mkdir(other)
            with open(
                os.path.join(other, "zz.txt"), "w", encoding="utf-8"
            ) as handle:
                handle.write("one\ntwo\nthree\n")
            doc = Path(tmp) / "doc_cite_root.md"
            doc.write_text(
                _clean_doc() + "see zz.txt" + ":%d" % 3 + "\n",
                encoding="utf-8",
            )
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ), mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, out, _ = _run_cli(
                    [
                        "judge",
                        "run",
                        str(doc),
                        "--source",
                        paths["source"],
                        "--root",
                        tmp,
                        "--member",
                        "app",
                        "--cite-root",
                        other,
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("GATE: ok", out)
            lines = [
                line
                for line in out.splitlines()
                if line.startswith("cites also read: ")
            ]
            self.assertEqual(len(lines), 1)
            self.assertIn(os.path.abspath(other), lines[0])

    @needs_git
    def test_t2_missing_cite_root_is_code_2(self):
        with temp_dir(prefix="pl-test-bl129b-") as tmp:
            paths = _write_repo(tmp, two_members=True)
            doc = Path(tmp) / "doc_cite_root.md"
            doc.write_text(
                _clean_doc() + "see zz.txt" + ":%d" % 3 + "\n",
                encoding="utf-8",
            )
            missing = os.path.join(tmp, "missing")
            ok_result = RunResult("j1", "DONE", 0, 1.0, False)
            with mock.patch(
                "packleader.agents.template.run_and_wait",
                return_value=ok_result,
            ) as mock_run, mock.patch(
                "packleader.jobs.output", return_value=PASS_RAW
            ):
                code, _, err = _run_cli(
                    [
                        "judge",
                        "run",
                        str(doc),
                        "--source",
                        paths["source"],
                        "--root",
                        tmp,
                        "--member",
                        "app",
                        "--cite-root",
                        missing,
                    ]
                )
            self.assertEqual(code, 2)
            self.assertIn("--cite-root", err)
            self.assertIn("is not a directory", err)
            mock_run.assert_not_called()
            self.assertFalse(
                (
                    Path(tmp) / ".packleader" / "judge" / "wt"
                ).exists()
            )

    @needs_git
    def test_t3_no_flag_fails_and_prints_no_line(self):
        with temp_dir(prefix="pl-test-bl129b-") as tmp:
            paths = _write_repo(tmp, two_members=True)
            other = os.path.join(tmp, "other")
            os.mkdir(other)
            with open(
                os.path.join(other, "zz.txt"), "w", encoding="utf-8"
            ) as handle:
                handle.write("one\ntwo\nthree\n")
            doc = Path(tmp) / "doc_cite_root.md"
            doc.write_text(
                _clean_doc() + "see zz.txt" + ":%d" % 3 + "\n",
                encoding="utf-8",
            )
            code, out, _ = _run_cli(
                [
                    "judge",
                    "run",
                    str(doc),
                    "--source",
                    paths["source"],
                    "--root",
                    tmp,
                    "--member",
                    "app",
                ]
            )
            self.assertEqual(code, 1)
            self.assertIn("GATE: fail", out)
            self.assertNotIn("cites also read", out)

    def test_t4_member_hint_names_cite_root(self):
        hint = cites.member_hint(
            ["zz.txt not found: cite it with its directory"],
            ["app", "srv"],
        )
        self.assertIn("pl judge run --cite-root <dir>", hint)
        self.assertTrue(
            hint.startswith(
                "note: a cite of a file in another member's repository"
            )
        )


if __name__ == "__main__":
    unittest.main()
