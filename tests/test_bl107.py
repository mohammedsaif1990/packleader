"""Scope flags for `pl verify` (BL-107)."""

import unittest

from packleader import config
from packleader import verify as verify_mod
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_gate import _base_data
from tests.test_verify import _open_round
from tests.test_verify import _verify
from tests.test_verify import _write_config


def E(added, removed, binary=False):
    return {
        "binary": binary, "added": added, "removed": removed,
        "added_lines": [],
    }


def _round(tmp):
    base = "".join("line %d\n" % i for i in range(1, 21))
    ctx = _open_round(
        tmp, brief_text="Change `a.py:1`.\n", report_text="done\n",
        base_a=base,
    )
    lines = ["line %d\n" % i for i in range(1, 21)]
    lines[0] = "first\n"
    lines[14] = "other\n"
    ctx["repo"].joinpath("a.py").write_text(
        "".join(lines), encoding="utf-8", newline="\n"
    )
    ctx["repo"].joinpath("b.py").write_text(
        "y = 1\n", encoding="utf-8", newline="\n"
    )
    return ctx


class Bl107Test(unittest.TestCase):
    def test_bl107_t1_file_the_brief_does_not_name(self):
        self.assertEqual(
            verify_mod._scope_flags(
                "Change `pkg/a.py:3`.\n",
                {"pkg/a.py": E(1, 1), "pkg/b.py": E(2, 0)},
                {"pkg/a.py": [(3, 1)]},
            ),
            ["pkg/b.py: changed, but the brief does not name this file"],
        )

    def test_bl107_t2_changes_away_from_the_cited_lines(self):
        self.assertEqual(
            verify_mod._scope_flags(
                "`pkg/a.py:10-12`\n",
                {"pkg/a.py": E(7, 4)},
                {"pkg/a.py": [
                    (5, 0), (6, 0), (11, 1), (15, 1), (16, 1),
                    (40, 2), (90, 0),
                ]},
            ),
            [
                "pkg/a.py: 4 of 7 changes are away from the lines the "
                "brief cites (at line 5, 16, 40, 90)"
            ],
        )

    def test_bl107_t3_long_list_of_away_changes_is_cut(self):
        self.assertEqual(
            verify_mod._scope_flags(
                "`pkg/a.py:1`\n",
                {"pkg/a.py": E(7, 7)},
                {"pkg/a.py": [(100 + 10 * i, 1) for i in range(7)]},
            ),
            [
                "pkg/a.py: 7 of 7 changes are away from the lines the "
                "brief cites (at line 100, 110, 120, 130, 140 and 2 more)"
            ],
        )

    def test_bl107_t4_file_that_loses_far_more_lines_than_cited(self):
        self.assertEqual(
            verify_mod._scope_flags(
                "`pkg/a.py:10-12`\n",
                {"pkg/a.py": E(0, 30)},
                {"pkg/a.py": [(10, 30)]},
            ),
            ["pkg/a.py: removes 30 lines; the brief cites 3 lines "
             "of this file"],
        )
        self.assertEqual(
            verify_mod._scope_flags(
                "`pkg/a.py:10-12`\n",
                {"pkg/a.py": E(0, 10)},
                {"pkg/a.py": [(10, 10)]},
            ),
            [],
        )
        self.assertEqual(
            verify_mod._scope_flags(
                "`pkg/a.py:10-12` and `pkg/a.py:11-20`\n",
                {"pkg/a.py": E(0, 22)},
                {"pkg/a.py": [(10, 5)]},
            ),
            [],
        )
        self.assertEqual(
            verify_mod._scope_flags(
                "`pkg/a.py:10-12` and `pkg/a.py:11-20`\n",
                {"pkg/a.py": E(0, 23)},
                {"pkg/a.py": [(10, 5)]},
            ),
            ["pkg/a.py: removes 23 lines; the brief cites 11 lines "
             "of this file"],
        )
        self.assertEqual(
            verify_mod._scope_flags(
                "See `pkg/b.py:1` and `pkg/a.py`.\n",
                {"pkg/a.py": E(0, 11)},
                {"pkg/a.py": [(1, 11)]},
            ),
            ["pkg/a.py: removes 11 lines; the brief cites 0 lines "
             "of this file"],
        )

    def test_bl107_t5_brief_without_a_cite_checks_nothing(self):
        self.assertEqual(
            verify_mod._scope_flags(
                "Change a.py and more.\n", {"b.py": E(1, 0)}, {}
            ),
            [],
        )
        self.assertEqual(
            verify_mod._scope_flags("", {"b.py": E(1, 0)}, {}),
            [],
        )

    def test_bl107_t6_naming_rules(self):
        text = "`a.py:1` `other/test_a.py:2` `src/pkg/m.py`"
        self.assertTrue(verify_mod._scope_named(text, "pkg/a.py"))
        self.assertTrue(verify_mod._scope_named(text, "lib/src/pkg/m.py"))
        self.assertFalse(verify_mod._scope_named(text, "tests/test_a.py"))
        self.assertFalse(verify_mod._scope_named("`data.py:1`", "a.py"))
        self.assertEqual(
            verify_mod._scope_flags(
                "pkg\\a.py:3\n",
                {"pkg/a.py": E(1, 1)},
                {"pkg/a.py": [(3, 1)]},
            ),
            [],
        )

    def test_bl107_t7_cites_are_read(self):
        self.assertEqual(
            verify_mod._scope_cites(
                "`pkg/a.py:10` and `:50-52`, then `./pkg/b.py:9-7`\n"
            ),
            [("pkg/a.py", 10, 10), ("pkg/a.py", 50, 52),
             ("pkg/b.py", 7, 9)],
        )
        self.assertEqual(verify_mod._scope_cites(":5 first\n"), [])
        self.assertEqual(
            verify_mod._scope_cited_lines([(1, 5), (3, 8), (20, 20)]), 9
        )
        self.assertEqual(verify_mod._scope_cited_lines([]), 0)

    def test_bl107_t8_many_unnamed_files_are_cut(self):
        changed = {"n%02d.py" % i: E(1, 0) for i in range(13)}
        result = verify_mod._scope_flags("`a.py:1`\n", changed, {})
        self.assertEqual(len(result), 11)
        self.assertEqual(
            result[0], "n00.py: changed, but the brief does not name this file"
        )
        self.assertTrue(result[9].startswith("n09.py: "))
        self.assertEqual(
            result[-1], "scope: 3 more changed files that the brief "
            "does not name"
        )

    def test_bl107_t9_binary_files(self):
        self.assertEqual(
            verify_mod._scope_flags(
                "`img.png` and `a.py:1`\n",
                {"img.png": E(0, 0, binary=True)},
                {},
            ),
            [],
        )
        self.assertEqual(
            verify_mod._scope_flags(
                "`img.png` and `a.py:1`\n",
                {"other.png": E(0, 0, binary=True)},
                {},
            ),
            ["other.png: changed, but the brief does not name this file"],
        )

    def test_bl107_t10_verify_prints_and_stores_the_flags(self):
        with temp_dir(prefix="pl-test-bl107-t10-") as tmp:
            ctx = _round(tmp)
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertIn(
                "FLAG a.py: 1 of 2 changes are away from the lines the "
                "brief cites (at line 15)",
                out.splitlines(),
            )
            self.assertIn(
                "FLAG b.py: changed, but the brief does not name this file",
                out.splitlines(),
            )
            self.assertTrue(out.endswith("verify: ok\n"), out)
            step = state.load(ctx["batch"])["members"]["app"]["rounds"][0][
                "steps"
            ]["verify"]
            self.assertEqual(
                step["findings"],
                [
                    {
                        "kind": "flag",
                        "text": "a.py: 1 of 2 changes are away from the "
                        "lines the brief cites (at line 15)",
                    },
                    {
                        "kind": "flag",
                        "text": "b.py: changed, but the brief does not "
                        "name this file",
                    },
                ],
            )

    def test_bl107_t11_scope_off_skips_the_check(self):
        with temp_dir(prefix="pl-test-bl107-t11-") as tmp:
            ctx = _round(tmp)
            code, out, err = _verify(ctx)
            self.assertIn(
                "FLAG b.py: changed, but the brief does not name this file",
                out.splitlines(),
            )
            _write_config(ctx["root"], '[verify]\nscope = "off"\n')
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0)
            self.assertNotIn("FLAG ", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)
            step = state.load(ctx["batch"])["members"]["app"]["rounds"][0][
                "steps"
            ]["verify"]
            self.assertEqual(step["findings"], [])

    def test_bl107_t12_config_checks_scope(self):
        data = _base_data()
        data["verify"] = {"scope": "loud"}
        self.assertIn(
            "verify.scope: must be one of flag, off",
            config.validate(data)[0],
        )
        data = _base_data()
        data["verify"] = {"scope": "off"}
        errors, warnings = config.validate(data)
        self.assertFalse(
            any("verify.scope" in item for item in errors)
        )
        self.assertFalse(
            any("verify.scope" in item for item in warnings)
        )


if __name__ == "__main__":
    unittest.main()
