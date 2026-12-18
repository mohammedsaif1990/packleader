"""`pl config show` and `pl config get` list settings (BL-147a)."""

import contextlib
import io
import json
import unittest

from packleader import cli, config, settings
from tests.support import temp_dir
from tests.test_config import MINIMAL_TOML, _write_pack


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class ShowDefaultsTest(unittest.TestCase):
    def test_t1_show_minimal_lists_defaults(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, _ = _run(["config", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn("judge.max_items = 5  (default)", out)
        self.assertIn("policy.min_judge_score = 8  (default)", out)
        self.assertIn("commit.trailer = (none)  (default)", out)
        self.assertIn("verify.eol = \"lf\"  (default)", out)
        self.assertIn("product acme", out)


class ShowSetValuesTest(unittest.TestCase):
    def test_t2_show_lists_set_values(self):
        extra = "\n[judge]\nmax_items = 3\nrules = [\"a.md\", \"b.md\"]\n\n[policy]\nauto_merge_when_clean = true\n"
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + extra)
            code, out, _ = _run(["config", "show", "--root", tmp])
        self.assertEqual(code, 0)
        self.assertIn("judge.max_items = 3  (set)", out)
        self.assertIn("judge.rules = [\"a.md\", \"b.md\"]  (set)", out)
        self.assertIn("policy.auto_merge_when_clean = true  (set)", out)
        self.assertIn("judge.edit_lines = 0  (default)", out)


class ShowJsonTest(unittest.TestCase):
    def test_t3_show_json_shape(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, _ = _run(["config", "show", "--json", "--root", tmp])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["product"], "acme")
        self.assertEqual(len(data["settings"]), len(settings.SETTINGS))
        row = None
        for item in data["settings"]:
            if item["key"] == "judge.edit_lines":
                row = item
        self.assertIsNotNone(row)
        self.assertEqual(row["value"], 0)
        self.assertEqual(row["source"], "default")
        self.assertEqual(row["default"], 0)
        self.assertEqual(row["type"], "int")
        self.assertTrue(row["description"])


class GetValueTest(unittest.TestCase):
    def test_t4_get_single_values(self):
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML)
            code, out, _ = _run(["config", "get", "judge.max_items", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "5\n")
            code, out, _ = _run(["config", "get", "commit.trailer", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "(none)\n")
            code, out, _ = _run(["config", "get", "judge.max_items", "--json", "--root", tmp])
            self.assertEqual(code, 0)
            row = json.loads(out)
            self.assertEqual(row["key"], "judge.max_items")
            self.assertEqual(row["value"], 5)
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[judge]\nmax_items = 3\n")
            code, out, _ = _run(["config", "get", "judge.max_items", "--root", tmp])
            self.assertEqual(code, 0)
            self.assertEqual(out, "3\n")


class GetUnknownTest(unittest.TestCase):
    def test_t5_get_unknown_setting(self):
        with temp_dir() as tmp:
            code, out, err = _run(["config", "get", "judge.nope", "--root", tmp])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("unknown setting 'judge.nope'", err)


class LoadErrorTest(unittest.TestCase):
    def test_t6_missing_and_invalid_pack(self):
        with temp_dir() as tmp:
            code, _, err = _run(["config", "show", "--root", tmp])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[judge]\nmax_items = 0\n")
            code, _, err = _run(["config", "show", "--root", tmp])
        self.assertEqual(code, 1)
        self.assertIn("judge.max_items", err)
        with temp_dir() as tmp:
            _write_pack(tmp, MINIMAL_TOML + "\n[judge]\nmax_items = 0\n")
            code, _, err = _run(["config", "get", "judge.max_items", "--root", tmp])
        self.assertEqual(code, 1)
        self.assertIn("judge.max_items", err)


class DefaultsValidateTest(unittest.TestCase):
    def test_t7_defaults_validate_and_find(self):
        keys = [item.key for item in settings.SETTINGS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIsNotNone(settings.find("judge.max_items"))
        self.assertIsNone(settings.find("x.y"))
        for item in settings.SETTINGS:
            if item.default is None:
                continue
            table, _, name = item.key.partition(".")
            data = {"version": "0.0.1", "schema": 1, "product": "acme", "members": {"api": {"role": "api", "base": "main"}}, table: {name: item.default}}
            self.assertEqual(config.validate(data), ([], []))


if __name__ == "__main__":
    unittest.main()
