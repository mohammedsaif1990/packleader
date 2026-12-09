"""BL-41 `pl init`: a valid pack in one command (audit/31)."""

import contextlib
import io
import unittest
from pathlib import Path

import packleader
from packleader import cli, config
from tests.support import temp_dir


def _run(argv):
    """Run the CLI with captured output; return (code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _pack_text(root):
    return (Path(root) / ".packleader" / "product.toml").read_text(
        encoding="utf-8"
    )


class InitDefaultsTest(unittest.TestCase):
    def test_bl41_t1_defaults_from_dir_name(self):
        with temp_dir(prefix="pl-test-init-t1-") as tmp:
            target = Path(tmp) / "My Shop!"
            target.mkdir()
            code, out, err = _run(["init", "--root", str(target)])
            self.assertEqual(code, 0)
            loaded = config.load(str(target))
            self.assertEqual(loaded.errors, [])
            self.assertEqual(loaded.warnings, [])
            self.assertEqual(loaded.data["product"], "my-shop")
            self.assertEqual(
                loaded.data["members"],
                {"my-shop": {"role": "app", "base": "main"}},
            )
            self.assertEqual(loaded.data["version"], packleader.__version__)
            self.assertIn("created ", out)
            self.assertIn("next: pl config check", out)


class InitMembersTest(unittest.TestCase):
    def test_bl41_t2_several_members_with_base(self):
        with temp_dir(prefix="pl-test-init-t2-") as tmp:
            code, out, err = _run(
                [
                    "init", "--root", tmp,
                    "--product", "demo",
                    "--member", "api:server",
                    "--member", "web:client:develop",
                ]
            )
            self.assertEqual(code, 0)
            loaded = config.load(tmp)
            self.assertEqual(loaded.errors, [])
            self.assertEqual(loaded.warnings, [])
            self.assertEqual(list(loaded.data["members"]), ["api", "web"])
            self.assertEqual(
                loaded.data["members"]["api"],
                {"role": "server", "base": "main"},
            )
            self.assertEqual(
                loaded.data["members"]["web"],
                {"role": "client", "base": "develop"},
            )
            text = _pack_text(tmp)
            self.assertLess(
                text.index("[members.api]"), text.index("[members.web]")
            )


class InitMemberErrorsTest(unittest.TestCase):
    def test_bl41_t3_bad_member_values(self):
        with temp_dir(prefix="pl-test-init-t3a-") as tmp:
            code, out, err = _run(["init", "--root", tmp, "--member", "api"])
            self.assertEqual(code, 2)
            self.assertIn(
                "--member must be ID:ROLE[:BASE] (got api)", err
            )
            self.assertFalse(
                (Path(tmp) / ".packleader" / "product.toml").exists()
            )
        with temp_dir(prefix="pl-test-init-t3b-") as tmp:
            code, out, err = _run(
                ["init", "--root", tmp, "--member", "API:x"]
            )
            self.assertEqual(code, 2)
            self.assertIn("--member must be ID:ROLE[:BASE] (got API:x)", err)
            self.assertFalse(
                (Path(tmp) / ".packleader" / "product.toml").exists()
            )
        with temp_dir(prefix="pl-test-init-t3c-") as tmp:
            code, out, err = _run(
                ["init", "--root", tmp, "--member", "a:b", "--member", "a:c"]
            )
            self.assertEqual(code, 2)
            self.assertIn("member a given twice", err)
            self.assertFalse(
                (Path(tmp) / ".packleader" / "product.toml").exists()
            )


class InitExistsTest(unittest.TestCase):
    def test_bl41_t4_existing_file_kept(self):
        with temp_dir(prefix="pl-test-init-t4-") as tmp:
            pack = Path(tmp) / ".packleader" / "product.toml"
            pack.parent.mkdir(parents=True, exist_ok=True)
            pack.write_text("x", encoding="utf-8")
            code, out, err = _run(["init", "--root", tmp])
            self.assertEqual(code, 2)
            self.assertIn("exists; edit it or remove it first", err)
            self.assertEqual(pack.read_text(encoding="utf-8"), "x")


class InitHintTest(unittest.TestCase):
    def test_bl41_t5_missing_file_hint(self):
        with temp_dir(prefix="pl-test-init-t5-") as tmp:
            loaded = config.load(tmp)
        self.assertEqual(len(loaded.errors), 1)
        self.assertTrue(
            loaded.errors[0].endswith(": not found (run pl init to create it)")
        )


class InitNamesTest(unittest.TestCase):
    def test_bl41_t6_odd_dir_names(self):
        with temp_dir(prefix="pl-test-init-t6a-") as tmp:
            target = Path(tmp) / "a_b"
            target.mkdir()
            code, out, err = _run(["init", "--root", str(target)])
            self.assertEqual(code, 0)
            self.assertEqual(config.load(str(target)).data["product"], "a-b")
        with temp_dir(prefix="pl-test-init-t6b-") as tmp:
            target = Path(tmp) / "___"
            target.mkdir()
            code, out, err = _run(["init", "--root", str(target)])
            self.assertEqual(code, 0)
            loaded = config.load(str(target))
            self.assertEqual(loaded.data["product"], "product")
            self.assertEqual(list(loaded.data["members"]), ["product"])
        with temp_dir(prefix="pl-test-init-t6c-") as tmp:
            code, out, err = _run(
                ["init", "--root", tmp, "--product", "Bad_Name"]
            )
            self.assertEqual(code, 2)
            self.assertIn("--product must match", err)
            self.assertFalse(
                (Path(tmp) / ".packleader" / "product.toml").exists()
            )


if __name__ == "__main__":
    unittest.main()
