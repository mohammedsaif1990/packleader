"""`pl config set` changes one setting in product.toml (BL-147b)."""

import contextlib
import io
import tomllib
import unittest
from pathlib import Path

from packleader import cli, settings
from tests.support import temp_dir
from tests.test_config import MINIMAL_TOML, _write_pack


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _product_path(tmp):
    return Path(tmp) / ".packleader" / "product.toml"


def _product_text(tmp):
    # _write_pack writes CRLF on Windows; the editor keeps the line endings, so compare as LF
    return _product_path(tmp).read_bytes().decode("utf-8").replace("\r\n", "\n")


class SetExistingKeyTest(unittest.TestCase):
    def test_t1_set_replaces_key_line(self):
        text = MINIMAL_TOML + "\n[judge]\n# keep me\nmax_items = 3  # old note\nedit_lines = 2\n"
        with temp_dir() as tmp:
            _write_pack(tmp, text)
            code, out, _ = _run(["config", "set", "judge.max_items", "4", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "set judge.max_items = 4\n")
            file_text = _product_text(tmp)
        self.assertIn("# keep me", file_text)
        self.assertIn("max_items = 4\n", file_text)
        self.assertIn("edit_lines = 2", file_text)
        self.assertNotIn("old note", file_text)
        self.assertEqual(tomllib.loads(file_text)["judge"]["max_items"], 4)


class SetInsertAfterHeaderTest(unittest.TestCase):
    def test_t2_set_inserts_after_header(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + '\n[judge]\nrules = ["a.md"]\n')
            code, out, _ = _run(["config", "set", "judge.edit_lines", "2", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "set judge.edit_lines = 2\n")
            file_text = _product_text(tmp)
            self.assertIn("[judge]\nedit_lines = 2\nrules = [\"a.md\"]", file_text)
            code, out, _ = _run(["config", "get", "judge.edit_lines", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "2\n")


class SetNewSectionTest(unittest.TestCase):
    def test_t3_set_appends_new_section(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, _ = _run(["config", "set", "policy.auto_merge_when_clean", "true", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "set policy.auto_merge_when_clean = true\n")
            file_text = _product_text(tmp)
            self.assertTrue(file_text.startswith(MINIMAL_TOML))
            self.assertTrue(file_text.endswith("\n[policy]\nauto_merge_when_clean = true\n"))
            code, out, _ = _run(["config", "show", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertIn("policy.auto_merge_when_clean = true  (set)", out)


class SetListAndStringTest(unittest.TestCase):
    def test_t4_set_list_and_string(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, _, _ = _run(["config", "set", "judge.rules", "a.md, b.md", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(tomllib.loads(_product_text(tmp))["judge"]["rules"], ["a.md", "b.md"])
            code, _, _ = _run(["config", "set", "commit.trailer", "Co-Authored-By: X", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(tomllib.loads(_product_text(tmp))["commit"]["trailer"], "Co-Authored-By: X")
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + '\n[judge]\nrules = [\n  "x.md",\n  "y.md",\n]\nmax_items = 2\n')
            code, out, _ = _run(["config", "set", "judge.rules", "z.md", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, 'set judge.rules = ["z.md"]\n')
            file_text = _product_text(tmp)
            self.assertTrue(file_text.endswith('[judge]\nrules = ["z.md"]\nmax_items = 2\n'))


class UnsetTest(unittest.TestCase):
    def test_t5_unset_removes_key(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[judge]\nmax_items = 3\nedit_lines = 2\n")
            code, out, _ = _run(["config", "set", "judge.max_items", "--unset", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "unset judge.max_items (default 5)\n")
            self.assertEqual(tomllib.loads(_product_text(tmp))["judge"], {"edit_lines": 2})
            before = _product_path(tmp).read_bytes()
            code, out, _ = _run(["config", "set", "judge.max_items", "--unset", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertTrue(out.startswith("unchanged:"))
            self.assertEqual(_product_path(tmp).read_bytes(), before)


class SetRefusedTest(unittest.TestCase):
    def test_t6_refused_calls_leave_file_alone(self):
        cases = [
            (["config", "set", "judge.nope", "1"], 2, "unknown setting"),
            (["config", "set", "judge.max_items", "abc"], 2, "expected an integer"),
            (["config", "set", "verify.eol", "crlf"], 2, "expected one of lf, off"),
            (["config", "set", "policy.auto_merge_when_clean", "maybe"], 2, "expected true or false"),
            (["config", "set", "judge.max_items"], 2, "give a value"),
            (["config", "set", "judge.max_items", "3", "--unset"], 2, "not both"),
            (["config", "set", "judge.max_items", "0"], 1, "judge.max_items"),
            (["config", "set", "policy.min_judge_score", "11"], 1, "policy.min_judge_score"),
        ]
        for argv, code, needle in cases:
            with temp_dir() as tmp:
                _write_pack(tmp, MINIMAL_TOML)
                before = _product_path(tmp).read_bytes()
                full = list(argv) + ["--root", tmp]
                got, out, err = _run(full)
                self.assertEqual(got, code, argv)
                self.assertEqual(out, "", argv)
                self.assertIn(needle, err, argv)
                self.assertEqual(_product_path(tmp).read_bytes(), before, argv)


class SetCrlfTest(unittest.TestCase):
    def test_t7_crlf_stays_crlf(self):
        raw = (MINIMAL_TOML + "\n[judge]\nmax_items = 3\n").replace("\n", "\r\n")
        with temp_dir() as tmp:
            pack_dir = Path(tmp) / ".packleader"
            pack_dir.mkdir(parents=True, exist_ok=True)
            (_product_path(tmp)).write_bytes(raw.encode("utf-8"))
            code, _, _ = _run(["config", "set", "judge.max_items", "4", "--root", tmp])
            self.assertEqual(code, 0)
            code, _, _ = _run(["config", "set", "judge.edit_lines", "1", "--root", tmp])
            self.assertEqual(code, 0)
            data = _product_path(tmp).read_bytes()
            self.assertIn(b"max_items = 4\r\n", data)
            self.assertIn(b"edit_lines = 1\r\n", data)
            self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))


class SetUneditableTest(unittest.TestCase):
    def test_t8_inline_table_and_missing_pack(self):
        with temp_dir() as tmp:
            _write_pack(tmp, "judge = { max_items = 3 }\n" + MINIMAL_TOML)
            before = _product_path(tmp).read_bytes()
            code, out, err = _run(["config", "set", "judge.edit_lines", "2", "--root", tmp])
            self.assertEqual(code, 1)
            self.assertIn("cannot edit", err)
            self.assertEqual(_product_path(tmp).read_bytes(), before)
        with temp_dir() as tmp:
            code, out, err = _run(["config", "set", "judge.max_items", "3", "--root", tmp])
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("not found", err)


class HelpersTest(unittest.TestCase):
    def test_t9_helpers(self):
        self.assertEqual(settings.toml_literal(["a", "b"]), '["a", "b"]')
        self.assertEqual(settings.toml_literal(True), "true")
        self.assertEqual(settings.toml_literal(3), "3")
        self.assertEqual(settings.toml_literal('x"y'), '"x\\"y"')
        self.assertEqual(settings.parse_value(settings.find("judge.rules"), ""), [])
        self.assertEqual(settings.parse_value(settings.find("judge.max_items"), " 7 "), 7)
        self.assertEqual(settings.edit_text("a = 1\n", "judge.max_items", "3"), "a = 1\n\n[judge]\nmax_items = 3\n")


if __name__ == "__main__":
    unittest.main()
