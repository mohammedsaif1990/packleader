"""BL-123 round 1: cites extensions, messages and --member (T1-T6)."""

import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_config import MINIMAL_TOML, _write_pack
from tests.test_judge_gate import _run_cli, _write_repo


def _write_lines(path, count, prefix="line"):
    text = "".join("%s %d\n" % (prefix, i) for i in range(1, count + 1))
    Path(path).write_text(text, encoding="utf-8")


class Bl123TemplateCitesTest(unittest.TestCase):
    def test_bl123_t1_template_cite_binds_to_its_own_file(self):
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            ui_dir = Path(tmp) / "ui"
            ui_dir.mkdir(parents=True, exist_ok=True)
            _write_lines(ui_dir / "bank.tmpl", 20)
            _write_lines(Path(tmp) / "app.js", 3)
            problems, report = cites.scan(
                "app.js:2\nui/bank.tmpl:16\n:17\n", [tmp]
            )
        self.assertEqual(problems, [])
        self.assertIn("--- ui/bank.tmpl:16", report)
        self.assertIn("--- ui/bank.tmpl:17", report)


class Bl123HostNameTest(unittest.TestCase):
    def test_bl123_t2_host_name_is_not_a_cite(self):
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            problems, report = cites.scan(
                "see api.example.com" + ":%d" % 443 + " in prose\n", [tmp]
            )
        self.assertEqual((problems, report), ([], ""))


class Bl123MessagesTest(unittest.TestCase):
    def test_bl123_t3_ambiguous_and_missing_are_named(self):
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            _write_repo(tmp)
            problems, _report = cites.scan("c.txt:1\nzz.txt:1\n", [tmp])
        self.assertEqual(
            problems,
            [
                "c.txt is ambiguous: found as other/c.txt, pkg/b/c.txt; cite it with its directory",
                "zz.txt not found: cite it with its directory",
            ],
        )
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            for i in range(1, 8):
                sub = Path(tmp) / ("d%d" % i)
                sub.mkdir(parents=True, exist_ok=True)
                (sub / "x.txt").write_text("one\n", encoding="utf-8")
            problems, _report = cites.scan("x.txt:1\n", [tmp])
        self.assertEqual(len(problems), 1)
        self.assertTrue(
            problems[0].startswith(
                "x.txt is ambiguous: found as d1/x.txt, d2/x.txt, "
                "d3/x.txt, d4/x.txt, d5/x.txt, ...;"
            )
        )


class Bl123MemberDirTest(unittest.TestCase):
    def test_bl123_t4_member_dir(self):
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            text = MINIMAL_TOML.replace(
                'base = "main"\n', 'base = "main"\npath = "api-src"\n'
            )
            _write_pack(tmp, text)
            self.assertEqual(
                cites.member_dir(tmp, "api"),
                (str(Path(tmp) / "api-src"), None),
            )
            self.assertEqual(
                cites.member_dir(tmp, "nope"),
                (None, "unknown member nope"),
            )
            text_clone = text.replace(
                'path = "api-src"\n',
                'path = "api-src"\njudge_path = "clone"\n',
            )
            _write_pack(tmp, text_clone)
            self.assertEqual(
                cites.member_dir(tmp, "api"),
                (str(Path(tmp) / "clone"), None),
            )
            _write_pack(tmp, MINIMAL_TOML)
            self.assertEqual(
                cites.member_dir(tmp, "api"), (str(tmp), None)
            )


class Bl123CliMemberTest(unittest.TestCase):
    def test_bl123_t5_cli_member_option(self):
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            text = MINIMAL_TOML.replace(
                'base = "main"\n', 'base = "main"\npath = "api-src"\n'
            )
            _write_pack(tmp, text)
            pkg_dir = Path(tmp) / "api-src" / "pkg"
            pkg_dir.mkdir(parents=True, exist_ok=True)
            _write_lines(pkg_dir / "a.txt", 3)
            other_dir = Path(tmp) / "other" / "pkg"
            other_dir.mkdir(parents=True, exist_ok=True)
            _write_lines(other_dir / "a.txt", 1)
            doc = Path(tmp) / "doc.md"
            doc.write_text("pkg/a.txt:2\n", encoding="utf-8")
            code, out, _err = _run_cli(
                ["judge", "cites", str(doc), "--root", tmp, "--member", "api"]
            )
            self.assertEqual(code, 0)
            self.assertIn("--- pkg/a.txt:2", out)
            code, _out, err = _run_cli(
                ["judge", "cites", str(doc), "--root", tmp, "--member", "nope"]
            )
            self.assertEqual(code, 2)
            self.assertIn("unknown member nope", err)
            code, out, _err = _run_cli(
                ["judge", "cites", str(doc), "--root", tmp]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "!! pkg/a.txt is ambiguous: found as "
                "api-src/pkg/a.txt, other/pkg/a.txt; cite it with its full path",
                out,
            )


class Bl123GateMemberTest(unittest.TestCase):
    def test_bl123_t6_gate_member_option(self):
        with temp_dir(prefix="pl-test-bl123-") as tmp:
            text = MINIMAL_TOML.replace(
                'base = "main"\n', 'base = "main"\npath = "api-src"\n'
            )
            _write_pack(tmp, text)
            pkg_dir = Path(tmp) / "api-src" / "pkg"
            pkg_dir.mkdir(parents=True, exist_ok=True)
            _write_lines(pkg_dir / "a.txt", 3)
            doc = Path(tmp) / "doc.md"
            doc.write_text("pkg/a.txt:2\n", encoding="utf-8")
            code, _out, err = _run_cli(
                ["judge", "gate", str(doc), "--root", tmp, "--member", "nope"]
            )
            self.assertEqual(code, 2)
            self.assertIn("unknown member nope", err)
            code, out, _err = _run_cli(
                ["judge", "gate", str(doc), "--root", tmp, "--member", "api"]
            )
            self.assertFalse(
                [line for line in out.splitlines() if "cite:" in line]
            )
            code, out, _err = _run_cli(
                ["judge", "gate", str(doc), "--root", tmp]
            )
            self.assertFalse(
                [line for line in out.splitlines() if "cite:" in line]
            )


if __name__ == "__main__":
    unittest.main()
