"""BL-145b: the red-on-base worktree gets the round worktree's installed Node packages."""

import os
import sys
import unittest
from pathlib import Path

from packleader import verify as verify_mod
from tests.support import temp_dir
from tests.test_verify import (
    _BASE_F,
    _ROUND_F,
    _open_round,
    _redbase_paths,
    _verify,
    _write_config,
)


def run_verify(tmp, with_deps):
    """Run a local verify round; with_deps controls node_modules in the round worktree."""
    ctx = _open_round(
        tmp,
        brief_text="# brief\n\n- T1 do the thing\n",
        report_text="done\n",
        base_a=_BASE_F,
    )
    _write_config(ctx["root"], test_cmd='"%s" {tests}' % sys.executable)
    (ctx["repo"] / "a.py").write_text(
        _ROUND_F, encoding="utf-8", newline="\n"
    )
    (ctx["repo"] / ".git" / "info" / "exclude").write_text(
        "node_modules/\n", encoding="utf-8", newline="\n"
    )
    if with_deps:
        pkg = ctx["repo"] / "node_modules" / "pkg" / "index.js"
        pkg.parent.mkdir(parents=True, exist_ok=True)
        pkg.write_text("x", encoding="utf-8", newline="\n")
    test_file = ctx["repo"] / "tests" / "test_a.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(
        "import os\n"
        "import sys\n"
        "sys.exit(\"1 failed\" if os.path.isfile(os.path.join(\"node_modules\", \"pkg\", \"index.js\")) else 0)\n",
        encoding="utf-8",
        newline="\n",
    )
    return (ctx, _verify(ctx))


class LinkDepsTest(unittest.TestCase):
    def test_bl145b_t1_linked_package_is_red(self):
        with temp_dir(prefix="pl-test-bl145b-t1-") as tmp:
            ctx, (code, out, err) = run_verify(tmp, True)
            self.assertIn("red-on-base: ok (rc 1)", out, out + err)

    def test_bl145b_t2_real_folder_survives(self):
        with temp_dir(prefix="pl-test-bl145b-t2-") as tmp:
            ctx, (code, out, err) = run_verify(tmp, True)
            self.assertIn("red-on-base: ok (rc 1)", out, out + err)
            self.assertEqual(
                (ctx["repo"] / "node_modules" / "pkg" / "index.js").read_text(
                    encoding="utf-8"
                ),
                "x",
            )
            self.assertEqual(_redbase_paths(tmp), [])

    def test_bl145b_t3_link_and_clear(self):
        with temp_dir(prefix="pl-test-bl145b-t3-") as tmp:
            src = Path(tmp) / "src"
            red = Path(tmp) / ".redbase-x-r1"
            pkg = src / "node_modules" / "pkg" / "index.js"
            pkg.parent.mkdir(parents=True, exist_ok=True)
            pkg.write_text("x", encoding="utf-8", newline="\n")
            red.mkdir(parents=True, exist_ok=True)
            self.assertTrue(verify_mod._link_deps(src, red))
            self.assertTrue(
                (red / "node_modules" / "pkg" / "index.js").is_file()
            )
            verify_mod._clear_redbase(tmp, str(red))
            self.assertFalse(os.path.lexists(str(red)))
            self.assertEqual(
                (src / "node_modules" / "pkg" / "index.js").read_text(
                    encoding="utf-8"
                ),
                "x",
            )

    def test_bl145b_t4_no_link(self):
        with temp_dir(prefix="pl-test-bl145b-t4-") as tmp:
            src = Path(tmp) / "src"
            red = Path(tmp) / ".redbase-y-r1"
            src.mkdir(parents=True, exist_ok=True)
            red.mkdir(parents=True, exist_ok=True)
            self.assertFalse(verify_mod._link_deps(src, red))
            self.assertFalse(
                os.path.lexists(str(red / "node_modules"))
            )
            (src / "node_modules").mkdir(parents=True, exist_ok=True)
            (red / "node_modules").mkdir(parents=True, exist_ok=True)
            self.assertFalse(verify_mod._link_deps(src, red))

    def test_bl145b_t5_no_deps_passes_on_base(self):
        with temp_dir(prefix="pl-test-bl145b-t5-") as tmp:
            ctx, (code, out, err) = run_verify(tmp, False)
            self.assertIn("new tests pass on base", out, out + err)
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
