"""BL-179a: `pl verify` names test files and stops false cases (audit/229)."""

import unittest

from packleader import verify as verify_mod
from tests.support import temp_dir
from tests.test_remote_verify import BASE_SHA, SHA40
from tests.test_remote_verify import (
    _cap_run,
    _open_remote,
    _pairs,
    _patched_jobs,
    _patched_remote,
)
from tests.test_verify import (
    _add_test_file,
    _open_round,
    _verify,
    _write_config,
)


def _flagged(brief, *paths):
    """Flags for `paths` under the brief, cited at line 1 of `a.py`."""
    text = "`a.py:1`\n" + brief
    changed = {
        path: {
            "binary": False,
            "added": 1,
            "removed": 0,
            "added_lines": [],
        }
        for path in paths
    }
    return [
        flag.split(": changed, but")[0]
        for flag in verify_mod._scope_flags(text, changed, {})
    ]


class NoTestFileTest(unittest.TestCase):
    def test_bl179a_t1_the_message_names_the_globs_and_the_setting(self):
        with temp_dir(prefix="pl-test-bl179a-t1-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="# brief\n\n- T1 do the thing\n",
                report_text="Implemented; done.\n",
            )
            _write_config(
                ctx["root"], 'test_globs = ["spec/*.rb", "*_it.py"]\n'
            )
            (ctx["repo"] / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL brief has test bullets but no test file changed"
                " (test files match spec/*.rb, *_it.py;"
                " members.app.test_globs in"
                " .packleader/product.toml sets this)",
                out,
            )


class ScopePatternTest(unittest.TestCase):
    def test_bl179a_t2_a_pattern_in_the_brief_names_its_files(self):
        brief = (
            "Add the key to `lib/l10n/app_*.arb`"
            " and `pkg/**/*_gen.go`."
        )
        self.assertEqual(
            _flagged(
                brief,
                "lib/l10n/app_en.arb",
                "mobile/lib/l10n/app_ar.arb",
                "pkg/a_gen.go",
                "pkg/x/y/b_gen.go",
            ),
            [],
        )

    def test_bl179a_t3_a_pattern_names_only_what_it_matches(self):
        brief = "Add the key to `lib/l10n/app_*.arb`."
        paths = [
            "lib/l10n/app_en.arb.bak",
            "lib/l10n/old/app_en.arb",
            "lib/l10n/untranslated.txt",
            "mylib/l10n/app_en.arb",
        ]
        self.assertEqual(_flagged(brief, *paths), paths)
        for span in ("`*.arb`", "`**/*.arb`", "`app_*`"):
            with self.subTest(span=span):
                self.assertEqual(
                    _flagged(
                        "Add the key to %s." % span,
                        "lib/l10n/app_en.arb",
                    ),
                    ["lib/l10n/app_en.arb"],
                )
        with self.subTest(span="no-backticks"):
            self.assertEqual(
                _flagged(
                    "Add the key to lib/l10n/app_*.arb.",
                    "lib/l10n/app_en.arb",
                ),
                ["lib/l10n/app_en.arb"],
            )


class ReportNamesTest(unittest.TestCase):
    def test_bl179a_t4_a_name_the_code_holds_is_not_reported(self):
        with temp_dir(prefix="pl-test-bl179a-t4-") as tmp:
            ctx = _open_round(
                tmp,
                base_a="def test_gone():\n    assert True\n",
                report_text=(
                    "test_send and test_gone and"
                    " test_tools and test_alpha pass\n"
                ),
            )
            (ctx["repo"] / "a.py").write_text(
                "x = test_send\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            (ctx["repo"] / "tests" / "test_tools.py").write_text(
                "def test_beta():\n    assert True\n",
                encoding="utf-8",
                newline="\n",
            )
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("report names", out)

    def test_bl179a_t5_a_name_only_a_document_holds_is_reported(self):
        with temp_dir(prefix="pl-test-bl179a-t5-") as tmp:
            ctx = _open_round(
                tmp,
                base_a="x = test_send\n",
                report_text=(
                    "test_ghost and test_sen and test_alpha pass\n"
                ),
            )
            (ctx["repo"] / "notes.md").write_text(
                "test_ghost\n", encoding="utf-8", newline="\n"
            )
            _add_test_file(ctx["repo"])
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1)
            self.assertIn(
                "FAIL report names test_ghost,"
                " which no changed test file contains",
                out,
            )
            self.assertIn(
                "FAIL report names test_sen,"
                " which no changed test file contains",
                out,
            )
            self.assertNotIn("report names test_alpha", out)

    def test_bl179a_t6_a_member_on_a_host_is_looked_up_there(self):
        with temp_dir(prefix="pl-test-bl179a-t6-") as tmp:
            root, batch = _open_remote(tmp)
            pairs = _pairs(
                report="test_send and test_ghost pass\n",
                extra=(
                    (
                        "grep -I",
                        SHA40 + ":src/a.py:test_send\n"
                        + SHA40 + ":docs/a.md:test_ghost\n"
                        + "__PL_RC=0",
                    ),
                ),
            )
            with _patched_remote(pairs) as fake, _patched_jobs():
                code, out, err = _cap_run(root, batch, no_red=True)
            self.assertEqual(code, 1, out + err)
            self.assertNotIn("report names test_send", out)
            self.assertIn(
                "FAIL report names test_ghost, which no changed",
                out,
            )
            hits = [text for text in fake.texts if "grep -I" in text]
            self.assertEqual(len(hits), 1)
            self.assertIn(
                "git -C /srv/app-wt/fix1 grep -I -o -w -F"
                " -e test_ghost -e test_send %s %s" % (BASE_SHA, SHA40),
                hits[0],
            )


if __name__ == "__main__":
    unittest.main()
