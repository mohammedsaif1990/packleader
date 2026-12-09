"""Audit folder skeleton for a batch (`pl plan new`, T1-T6)."""

import contextlib
import io
import unittest
from datetime import date
from pathlib import Path

from packleader import cli
from packleader import plan
from packleader.judge import gate
from tests.support import temp_dir


ONE_MEMBER_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.app]
role = "api"
base = "main"
"""

TWO_MEMBER_TOML = """\
version = "0.0.1"
schema = 1
product = "acme"

[members.app]
role = "api"
base = "main"

[members.srv]
role = "api"
base = "main"
"""


def _write_pack(root, text):
    pack_dir = Path(root) / ".packleader"
    pack_dir.mkdir(parents=True, exist_ok=True)
    path = pack_dir / "product.toml"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(err):
            code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _run_new(root, slug, member=None, today=None):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(err):
            code = plan.new(root, slug, member=member, today=today)
    return code, out.getvalue(), err.getvalue()


def _audit_names(root):
    audit = Path(root) / "audit"
    if not audit.is_dir():
        return []
    return sorted(child.name for child in audit.iterdir())


class B4dT1NewPlanTest(unittest.TestCase):
    def test_b4d_t1_cli_new(self):
        with temp_dir(prefix="pl-test-b4d-t1a-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, out, _err = _run_cli(
                ["plan", "new", "login-fix", "--root", tmp]
            )
            self.assertEqual(code, 0)
            folder = Path(tmp) / "audit" / "01-login-fix"
            self.assertTrue(folder.is_dir())
            names = sorted(
                child.name
                for child in folder.iterdir()
                if child.is_file()
            )
            self.assertEqual(
                names,
                [
                    "brief_app_r1.md",
                    "plan.md",
                    "source.md",
                    "tracker.md",
                ],
            )
            self.assertTrue(out.startswith("created "))

    def test_b4d_t1_direct_new_today(self):
        with temp_dir(prefix="pl-test-b4d-t1b-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, _err = _run_new(
                tmp, "login-fix", today=date(2026, 1, 2)
            )
            self.assertEqual(code, 0)
            tracker = (
                Path(tmp) / "audit" / "01-login-fix" / "tracker.md"
            ).read_text(encoding="utf-8")
            self.assertIn("01-login-fix", tracker)
            self.assertIn("2026-01-02", tracker)


class B4dT2NumberingTest(unittest.TestCase):
    def test_b4d_t2_numbering(self):
        with temp_dir(prefix="pl-test-b4d-t2a-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            audit = Path(tmp) / "audit"
            (audit / "07-old").mkdir(parents=True)
            (audit / "notes").mkdir(parents=True)
            code, _out, _err = _run_new(tmp, "retry")
            self.assertEqual(code, 0)
            self.assertTrue((audit / "08-retry").is_dir())
        with temp_dir(prefix="pl-test-b4d-t2b-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            audit = Path(tmp) / "audit"
            (audit / "123-x").mkdir(parents=True)
            code, _out, _err = _run_new(tmp, "retry")
            self.assertEqual(code, 0)
            self.assertTrue((audit / "124-retry").is_dir())


class B4dT3SlugTakenTest(unittest.TestCase):
    def test_b4d_t3_slug_taken(self):
        with temp_dir(prefix="pl-test-b4d-t3-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            audit = Path(tmp) / "audit"
            (audit / "03-login-fix").mkdir(parents=True)
            before = _audit_names(tmp)
            code, _out, err = _run_new(tmp, "login-fix")
            self.assertEqual(code, 2)
            self.assertIn("plan login-fix exists", err)
            self.assertEqual(_audit_names(tmp), before)


class B4dT4BadSlugTest(unittest.TestCase):
    def test_b4d_t4_bad_slug(self):
        with temp_dir(prefix="pl-test-b4d-t4-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, err = _run_new(tmp, "Login_Fix")
            self.assertEqual(code, 2)
            self.assertIn("slug must be lowercase", err)
            self.assertEqual(_audit_names(tmp), [])


class B4dT5GateSkeletonTest(unittest.TestCase):
    def test_b4d_t5_gate_skeleton(self):
        with temp_dir(prefix="pl-test-b4d-t5-") as tmp:
            _write_pack(tmp, ONE_MEMBER_TOML)
            code, _out, _err = _run_new(tmp, "login-fix")
            self.assertEqual(code, 0)
            text = (
                Path(tmp) / "audit" / "01-login-fix" / "brief_app_r1.md"
            ).read_text(encoding="utf-8")
            problems = gate.check(gate.document(text), [tmp])
            self.assertTrue(
                any("open question" in item for item in problems)
            )
            filled = gate.OPEN_QUESTION_RE.sub("x", text)
            again = gate.check(gate.document(filled), [tmp])
            self.assertFalse(
                any("open question" in item for item in again)
            )


class B4dT6MembersTest(unittest.TestCase):
    def test_b4d_t6_members(self):
        with temp_dir(prefix="pl-test-b4d-t6a-") as tmp:
            _write_pack(tmp, TWO_MEMBER_TOML)
            code, _out, err = _run_new(tmp, "login-fix")
            self.assertEqual(code, 2)
            self.assertIn(
                "--member is required (members: app, srv)", err
            )
            self.assertEqual(_audit_names(tmp), [])
        with temp_dir(prefix="pl-test-b4d-t6b-") as tmp:
            _write_pack(tmp, TWO_MEMBER_TOML)
            code, _out, _err = _run_new(
                tmp, "login-fix", member="srv"
            )
            self.assertEqual(code, 0)
            self.assertTrue(
                (
                    Path(tmp) / "audit" / "01-login-fix"
                    / "brief_srv_r1.md"
                ).is_file()
            )


if __name__ == "__main__":
    unittest.main()
