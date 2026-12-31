"""BL-277, BL-278: a long judge prompt says how long it is, and guards alone need a changed test file."""

import os
import unittest

from packleader.judge import gate, prompt
from tests.support import temp_dir
from tests.test_judge_gate import _clean_doc, _run_cli
from tests.test_judge_size import _git, needs_git


class LongPromptTest(unittest.TestCase):
    def test_bl277_t1_the_head_names_the_line_count_and_the_keys(self):
        document = "first {lines}\n" + "line\n" * 3000
        built = prompt.build(document, "the source", "/r", "main", "abc", rules="R")
        count = len(built.splitlines())
        self.assertGreater(count, 3000)
        head = built[:built.index("## The source it must cover")]
        self.assertIn("This prompt has %d lines. Read all of them" % count, head)
        self.assertIn("until line %d." % count, head)
        self.assertIn('the keys "score", "reason" and "defects"', head)
        self.assertIn("\nfirst {lines}\n", built)


GUARD = "- T1 (Do 1): `alpha` still works, `test_a` in %s. Regression guard (passes on base).\n"
RED = "- T1 asserts `alpha` works. Red on base: yes, missing module. (Do 1)\n"
SAYS = "every test bullet is a guard on a test that exists"


class OnlyGuardsTest(unittest.TestCase):
    def _doc(self, tmp, bullets, step="1. do it\n"):
        os.makedirs(os.path.join(tmp, "tests"), exist_ok=True)
        with open(os.path.join(tmp, "tests", "test_a.py"), "w", encoding="utf-8") as handle:
            handle.write("def test_a():\n    pass\n")
        return _clean_doc().replace(RED, bullets).replace("1. do it\n", step)

    def _problems(self, tmp, *parts):
        return [item for item in gate.check(self._doc(tmp, *parts), [tmp]) if SAYS in item]

    def test_bl278_t2_guards_on_existing_tests_need_a_changed_test_file(self):
        old = GUARD % "tests/test_a.py"
        with temp_dir(prefix="pl-test-bl278-t2-") as tmp:
            found = self._problems(tmp, old)
            self.assertEqual(len(found), 1, found)
            self.assertIn("name the test file to change in ## Do", found[0])
            self.assertIn('"No test: Do N because ..."', found[0])
            none = "- T1 (Do 1): `alpha` works, see tests/test_a.py. Red on base: none, it is a guard.\n"
            self.assertEqual(len(self._problems(tmp, none)), 1)

    def test_bl278_t3_a_round_that_can_pass_is_let_through(self):
        old = GUARD % "tests/test_a.py"
        with temp_dir(prefix="pl-test-bl278-t3-") as tmp:
            self.assertEqual(self._problems(tmp, old, "1. a.md and tests/test_a.py: do it\n"), [])
            self.assertEqual(self._problems(tmp, GUARD % "tests/test_new.py"), [])
            self.assertEqual(self._problems(tmp, GUARD % "app/AlphaTest.kt"), [])
            self.assertEqual(self._problems(tmp, old + RED.replace("T1", "T2")), [])
            gated = old.replace("(passes on base).", "(passes on base), proven by gate unit.")
            self.assertEqual(self._problems(tmp, gated), [])
            self.assertEqual(self._problems(tmp, GUARD % "the suite"), [])

    def test_bl278_t5_a_bad_pattern_list_gives_the_default_patterns(self):
        data = {"members": {"app": {"test_globs": ["a/**", 3]}, "web": {"test_globs": ["b/**"]}, "ops": {}}}
        default = list(gate.DEFAULT_TEST_GLOBS)
        found = [gate.member_globs(data, name) for name in ("app", "web", "ops")]
        self.assertEqual(found, [default, ["b/**"], default])
        self.assertEqual(gate.member_globs(data), ["b/**"])

    @needs_git
    def test_bl278_t4_the_command_reads_test_globs_of_the_member(self):
        with temp_dir(prefix="pl-test-bl278-t4-") as tmp:
            os.makedirs(os.path.join(tmp, ".packleader"))
            with open(os.path.join(tmp, ".packleader", "product.toml"), "w", encoding="utf-8") as handle:
                handle.write(
                    'version = "0.0.1"\nschema = 1\nproduct = "demo"\n\n[members.app]\nrole = "api"\nbase = "main"\n'
                    'test_globs = ["checks/**"]\n\n[members.web]\nrole = "api"\nbase = "main"\n'
                )
            path = os.path.join(tmp, "doc.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self._doc(tmp, GUARD % "tests/test_a.py", "1. add a line to checks/a.txt\n"))
            _git("init", cwd=tmp)
            _git("add", ".", cwd=tmp)
            _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init", cwd=tmp)
            for more in ([], ["--ref", "HEAD"]):
                for member, code in (("app", 0), ("web", 1)):
                    argv = ["judge", "gate", path, "--root", tmp, "--member", member]
                    rc, out, err = _run_cli(argv + more)
                    self.assertEqual((rc, SAYS in out), (code, code == 1), out + err)


if __name__ == "__main__":
    unittest.main()
