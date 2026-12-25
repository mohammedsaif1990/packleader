"""Rules block tests for BL-32 (Do 3)."""

import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli
from packleader import rules
from tests.support import temp_dir


def _read(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return handle.read()


class RenderTest(unittest.TestCase):
    def test_bl32_t1_render(self):
        block = rules.render()
        self.assertEqual(rules.RULES_VERSION, 12)
        self.assertTrue(block.startswith(rules.BEGIN))
        self.assertTrue(block.endswith(rules.END))
        self.assertNotIn("\r", block)
        self.assertFalse(block.endswith("\n"))
        self.assertIn("**Done:**", block)
        self.assertIn("**Ongoing:**", block)
        self.assertIn("**Left (needs you):**", block)
        self.assertIn(rules.DEFAULT_PL_NOTES, block)
        self.assertIn(rules.DEFAULT_RH_NOTES, block)
        custom = rules.render("A.md", "B.md")
        self.assertIn("A.md", custom)
        self.assertIn("B.md", custom)
        self.assertNotIn(rules.DEFAULT_PL_NOTES, custom)
        self.assertNotIn(rules.DEFAULT_RH_NOTES, custom)


class InstallMissingTest(unittest.TestCase):
    def test_bl32_t2_missing_file(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-t2-") as tmp:
            path = Path(tmp) / "sub" / "CLAUDE.md"
            word = rules.install(path, block)
            self.assertEqual(word, "created")
            self.assertEqual(
                path.read_text(encoding="utf-8"), block + "\n"
            )
            before = os.stat(path).st_mtime_ns
            word2 = rules.install(path, block)
            self.assertEqual(word2, "unchanged")
            self.assertEqual(os.stat(path).st_mtime_ns, before)


class InstallAppendReplaceTest(unittest.TestCase):
    def test_bl32_t3_append_and_replace(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-t3-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("# Mine\nkeep me")
            word = rules.install(path, block)
            self.assertEqual(word, "updated")
            self.assertEqual(
                _read(path),
                "# Mine\nkeep me\n\n" + block + "\n",
            )
        with temp_dir(prefix="pl-test-rules-t3b-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            old = (
                "top\n"
                + "<!-- packleader:rules begin v0 -->\nold\n"
                + "<!-- packleader:rules end -->\nbottom\n"
            )
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(old)
            word = rules.install(path, block)
            self.assertEqual(word, "updated")
            text = _read(path)
            self.assertTrue(text.startswith("top\n"))
            self.assertTrue(text.endswith("\nbottom\n"))
            self.assertIn(block, text)
            self.assertNotIn("old\n", text)


class LineEndingsTest(unittest.TestCase):
    def test_bl32_t4_crlf_and_bom(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-t4-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("a\r\nb\r\n")
            word = rules.install(path, block)
            self.assertEqual(word, "updated")
            with open(path, "r", encoding="utf-8", newline="") as handle:
                text = handle.read()
            self.assertIn("\r\n", text)
            self.assertNotIn("\n", text.replace("\r\n", ""))
        with temp_dir(prefix="pl-test-rules-t4b-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("\ufeffx\n")
            word = rules.install(path, block)
            self.assertEqual(word, "updated")
            with open(path, "r", encoding="utf-8", newline="") as handle:
                text = handle.read()
            self.assertTrue(text.startswith("\ufeff"))


class MalformedAndCheckTest(unittest.TestCase):
    def test_bl32_t5_malformed_and_check(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-t5-") as tmp:
            missing = Path(tmp) / "nope" / "CLAUDE.md"
            self.assertEqual(rules.check(missing, block), "missing")
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("hello\n")
            self.assertEqual(rules.check(path, block), "missing")
            bad = Path(tmp) / "bad.md"
            with open(bad, "w", encoding="utf-8", newline="") as handle:
                handle.write("x\n" + rules.BEGIN + "\npartial\n")
            with open(bad, "rb") as handle:
                before = handle.read()
            with self.assertRaises(rules.RulesError) as raised:
                rules.install(bad, block)
            self.assertIn(str(bad), str(raised.exception))
            with open(bad, "rb") as handle:
                self.assertEqual(handle.read(), before)
            target = Path(tmp) / "sub" / "CLAUDE.md"
            self.assertEqual(rules.install(target, block), "created")
            self.assertEqual(rules.check(target, block), "ok")
            other = rules.render("A.md", "B.md")
            self.assertEqual(
                rules.install(target, other), "updated"
            )
            self.assertEqual(rules.check(target, block), "outdated")


class RulesCliTest(unittest.TestCase):
    def test_bl32_t6_cli(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PACKLEADER_PL_NOTES", None)
            os.environ.pop("PACKLEADER_RH_NOTES", None)
            block = rules.render()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["rules", "show"])
            self.assertEqual(code, 0)
            self.assertEqual(out.getvalue(), block + "\n")
            with temp_dir(prefix="pl-test-rules-t6-") as tmp:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["rules", "install", "--root", tmp])
                self.assertEqual(code, 0)
                self.assertEqual(
                    out.getvalue().strip(),
                    "created: %s" % (Path(tmp) / "CLAUDE.md"),
                )
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["rules", "check", "--root", tmp])
                self.assertEqual(code, 0)
                self.assertIn("ok:", out.getvalue())
                (Path(tmp) / ".packleader").mkdir()
                (Path(tmp) / "CLAUDE.md").write_text("", encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["rules", "check", "--root", tmp])
                self.assertEqual(code, 1)
                self.assertIn("missing:", err.getvalue())
                self.assertIn("run pl rules install", err.getvalue())
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit) as raised:
                        cli.main(["rules", "install", "--root", tmp, "--user"])
                self.assertEqual(raised.exception.code, 2)


class RulesUserTargetTest(unittest.TestCase):
    def test_bl32_t7_user_target(self):
        with temp_dir(prefix="pl-test-rules-t7-") as tmp:
            with mock.patch(
                "pathlib.Path.home", return_value=Path(tmp)
            ):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["rules", "install", "--user"])
                self.assertEqual(code, 0)
                want = Path(tmp) / ".claude" / "CLAUDE.md"
                self.assertTrue(want.is_file())
                self.assertIn(
                    rules.BEGIN,
                    _read(want),
                )


class TokenRulesTest(unittest.TestCase):
    def test_bl60_t1_token_bullet(self):
        block = rules.render()
        self.assertIn("Keep tokens low", block)
        self.assertNotIn("/compact", block)
        self.assertIn("Never poll with sleep or check", block)
        self.assertIn("subagent that returns only its conclusion", block)
        lines = block.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("- Keep tokens low"))
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("- "))
        bullet = lines[start:end]
        self.assertEqual(len(bullet), 3)
        for line in bullet:
            self.assertLessEqual(len(line), 120)
        low = block.index("Keep tokens low")
        idle = block.index("When nothing is running")
        released = block.index("Use the released")
        self.assertLess(idle, low)
        self.assertLess(low, released)

    def test_bl60_t2_upgrade_v2_block(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-bl60-t2-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(
                    "x\n"
                    + "<!-- packleader:rules begin v2 -->\nold\n"
                    + "<!-- packleader:rules end -->\n"
                    + "y\n"
                )
            rules.install(path, block)
            text = _read(path)
            self.assertEqual(text.count("begin v12"), 1)
            self.assertIn("Keep tokens low", text)
            self.assertNotIn("begin v2", text)
            lines = text.splitlines()
            self.assertEqual(lines.count("x"), 1)
            self.assertEqual(lines.count("y"), 1)
            self.assertNotIn("old", lines)

    def test_bl71_t1_no_compact_rule(self):
        block = rules.render()
        self.assertNotIn("one item per session", block)
        self.assertNotIn("/compact", block)
        self.assertNotIn("150k", block)
        self.assertIn("Never poll with sleep or check loops", block)
        self.assertIn("Batch small reads into one command", block)
        lines = block.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("- Keep tokens low"))
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("- "))
        bullet = lines[start:end]
        self.assertEqual(len(bullet), 3)
        for line in bullet:
            self.assertLessEqual(len(line), 120)

    def test_bl71_t2_upgrade_v4_block(self):
        block = rules.render()
        with temp_dir(prefix="pl-test-rules-bl71-t2-") as tmp:
            path = Path(tmp) / "CLAUDE.md"
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(
                    "x\n"
                    + "<!-- packleader:rules begin v4 -->\nold\n"
                    + "<!-- packleader:rules end -->\n"
                    + "y\n"
                )
            self.assertEqual(rules.check(path, block), "outdated")
            self.assertEqual(rules.install(path, block), "updated")
            text = _read(path)
            self.assertEqual(text.count("begin v12"), 1)
            self.assertNotIn("begin v4", text)
            self.assertNotIn("/compact", text)
            lines = text.splitlines()
            self.assertEqual(lines.count("x"), 1)
            self.assertEqual(lines.count("y"), 1)
            self.assertNotIn("old", lines)
            self.assertEqual(rules.check(path, block), "ok")


if __name__ == "__main__":
    unittest.main()
