"""BL-177 `pl verify` flags the test functions that a round removed."""

import unittest

from packleader import verify_tests
from tests.support import temp_dir
from tests.test_remote_verify import (
    BASE_SHA,
    _UNIFIED_X,
    _cap_run,
    _open_remote,
    _pairs,
    _patched_jobs,
    _patched_remote,
)
from tests.test_verify import _open_round, _verify, _write_config


def _defs(*names):
    return "".join("def %s():\n    pass\n" % name for name in names)


def _lost(brief, files):
    changed = {}
    olds = {}
    news = {}
    for path, (old, new) in files.items():
        removed = 0 if old == "" else 1
        if new is None:
            added = []
        else:
            added = [(line + "\n").encode("utf-8") for line in new.splitlines()]
        changed[path] = (removed, added)
        olds[path] = old
        news[path] = new
    return verify_tests.lost_flags(
        brief, changed, lambda path: olds[path], lambda path: news[path]
    )


_SAMPLES = (
    ("tests/test_a.py", "class A:\n    def test_a(self): pass\n    async def test_b(self): pass\n#   def test_c(self):\ndef helper(): pass\n",
     ["test_a", "test_b"]),
    ("x_test.go", "func TestAdd(t *testing.T) {\n}\nfunc helper() {}\n", ["TestAdd"]),
    ("XTest.kt", "@Test\nfun `adds two`() {}\n@Test\n@Ignore(\"fun x(\")\nfun other() {}\nfun helper() {}\n// @Test\n// fun off() {}\n",
     ["adds two", "other"]),
    ("XTest.java", "@Test\r\npublic void a() {}\r\n@ParameterizedTest\r\nvoid b(int n) {}\r\nvoid helper() {}\r\n", ["a", "b"]),
    ("tests/x.rs", "#[test]\nfn a() {}\n#[tokio::test]\nasync fn b() {}\nfn helper() {}\n", ["a", "b"]),
    ("XTest.cs", "[Fact]\npublic void A() {}\n[Theory]\npublic async Task B(int n) {}\nvoid Helper() {}\n", ["A", "B"]),
    ("XTest.swift", "func testA() {}\n@Test func adds() {}\nfunc helper() {}\n", ["adds", "testA"]),
    ("a.test.ts", "it('does a', () => {})\n  test.skip(\"b\", () => {})\nit.each([\n  [1, 2],\n])('c %i', () => {})\nhelper('x')\n",
     ["b", "c %i", "does a"]),
    ("tests/data.json", "def test_a(): pass\n", []),
)


class Bl177Test(unittest.TestCase):
    def test_bl177_t1_names_in_each_language(self):
        for path, text, expected in _SAMPLES:
            with self.subTest(path=path):
                self.assertEqual(
                    sorted(verify_tests.names(path, text).elements()),
                    expected,
                )

    def test_bl177_t2_lost_flags(self):
        old = _defs("test_one", "test_two", "test_three")
        new_fourth = _defs("test_one", "test_two", "test_three", "test_four")
        self.assertEqual(
            _lost("brief\n", {"tests/test_a.py": (old, new_fourth)}), []
        )
        expected_gone = (
            "tests/test_a.py: tests removed or renamed, "
            "2 that the brief does not name: test_one, test_three; "
            "1 that the brief names: test_two"
        )
        self.assertEqual(
            _lost("Keep test_two.", {"tests/test_a.py": (old, "")}),
            [expected_gone],
        )
        self.assertEqual(
            _lost("Keep test_two.", {"tests/test_a.py": (old, None)}),
            [expected_gone],
        )
        self.assertEqual(
            _lost(
                "test_two_more",
                {
                    "tests/test_a.py": (old, _defs("test_one")),
                    "tests/test_b.py": ("", _defs("test_three")),
                },
            ),
            [
                "tests/test_a.py: tests removed or renamed, "
                "1 that the brief does not name: test_two"
            ],
        )
        self.assertEqual(
            _lost("brief\n", {"tests/test_a.py": (None, old)}),
            [
                "tests/test_a.py: cannot read this file at the base commit, "
                "so removed tests are not checked"
            ],
        )
        many_old = _defs(*("test_%02d" % i for i in range(23)))
        (line,) = _lost("brief\n", {"tests/test_a.py": (many_old, "")})
        self.assertTrue(line.endswith("test_18, test_19 and 3 more"), line)

    def test_bl177_t3_verify_flags_a_rewritten_test_file(self):
        with temp_dir(prefix="pl-test-bl177-t3-") as tmp:
            ctx = _open_round(
                tmp,
                report_text="done\n",
                base_a=_defs("test_one", "test_two"),
            )
            _write_config(ctx["root"], 'test_globs = ["a.py"]\n')
            (ctx["repo"] / "a.py").write_text(
                _defs("test_two", "test_new"),
                encoding="utf-8",
                newline="\n",
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "FLAG a.py: tests removed or renamed, "
                "1 that the brief does not name: test_one",
                out,
            )
            _write_config(
                ctx["root"],
                'test_globs = ["a.py"]\n[verify]\nscope = "off"\n',
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("FLAG ", out)

    def test_bl177_t4_verify_flags_a_deleted_test_file(self):
        with temp_dir(prefix="pl-test-bl177-t4-") as tmp:
            ctx = _open_round(
                tmp, report_text="done\n", base_a=_defs("test_one")
            )
            _write_config(ctx["root"], 'test_globs = ["a.py"]\n')
            (ctx["repo"] / "a.py").unlink()
            code, out, err = _verify(ctx)
            self.assertIn(
                "FLAG a.py: tests removed or renamed, "
                "1 that the brief does not name: test_one",
                out,
            )

    def test_bl177_t5_verify_reads_the_files_on_the_host(self):
        with temp_dir(prefix="pl-test-bl177-t5-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs(
                numstat="2\t4\ttests/test_x.py",
                unified=_UNIFIED_X,
                show_body="def test_x():\n    pass",
                extra=(
                    (
                        BASE_SHA + ":tests/test_x.py",
                        "def test_old():\n    pass\n__PL_RC=0",
                    ),
                ),
            )
            with _patched_remote(pairs), _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertIn(
                "FLAG tests/test_x.py: tests removed or renamed, "
                "1 that the brief does not name: test_old",
                out,
            )


if __name__ == "__main__":
    unittest.main()
