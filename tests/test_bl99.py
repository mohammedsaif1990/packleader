"""BL-99: the two first-run failures of `pl verify` name their fix."""

import unittest
from pathlib import Path

from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_verify import (
    _add_test_file,
    _open_round,
    _verify,
    _write_config,
)

TEST_CMD_FAIL = (
    "FAIL test_cmd missing for member app "
    '(set members.app.test_cmd in .packleader/product.toml, '
    'for example "python -m unittest {tests}")'
)

RED_TEST_CMD_FAIL = (
    "red-on-base: FAIL test_cmd missing for member app "
    '(set members.app.test_cmd in .packleader/product.toml, '
    'for example "python -m unittest {tests}")'
)

CR_HINT = (
    "HINT added lines end with CR: write these files again with LF line ends "
    "(for example: sed -i 's/\\r$//' FILE); "
    "a file that needs CRLF gets a line like \"*.bat text eol=crlf\" "
    'in .gitattributes; eol = "off" under [verify] in '
    ".packleader/product.toml turns this check off"
)


class Bl99Test(unittest.TestCase):
    def test_bl99_t1_test_cmd_names_the_key(self):
        with temp_dir(prefix="pl-test-bl99-t1-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 do the thing\n",
                report_text="done\n",
            )
            _write_config(ctx["root"], test_cmd=None)
            (Path(ctx["repo"]) / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            lines = out.splitlines()
            self.assertIn(TEST_CMD_FAIL, lines)
            self.assertIn(RED_TEST_CMD_FAIL, lines)
            self.assertNotIn("HINT added lines", out)

    def test_bl99_t2_cr_hint_once(self):
        with temp_dir(prefix="pl-test-bl99-t2-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n"
            )
            (Path(ctx["repo"]) / "a.py").write_bytes(b"x = 1\r\n")
            (Path(ctx["repo"]) / "b.py").write_bytes(b"y = 2\r\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertEqual(
                out.count(": added line ends with CR"), 2, out
            )
            lines = out.splitlines()
            hint_lines = [
                line for line in lines if line.startswith("HINT ")
            ]
            self.assertEqual(hint_lines, [CR_HINT], out)
            fail_indexes = [
                i for i, line in enumerate(lines)
                if line.startswith("FAIL ")
            ]
            red_indexes = [
                i for i, line in enumerate(lines)
                if line.startswith("red-on-base:")
            ]
            self.assertTrue(fail_indexes, out)
            self.assertTrue(red_indexes, out)
            hint_index = lines.index(CR_HINT)
            self.assertGreater(hint_index, fail_indexes[-1], out)
            self.assertLess(hint_index, red_indexes[0], out)
            findings = state.load(ctx["batch"])["members"]["app"][
                "rounds"
            ][0]["steps"]["verify"]["findings"]
            self.assertEqual(len(findings), 2, findings)
            for entry in findings:
                self.assertEqual(entry["kind"], "fail", findings)
            for entry in findings:
                self.assertNotIn("core.autocrlf", entry["text"])
            _write_config(ctx["root"], '[verify]\neol = "off"\n')
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("HINT", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)


if __name__ == "__main__":
    unittest.main()
