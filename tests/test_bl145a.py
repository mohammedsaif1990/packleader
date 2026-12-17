"""BL-145a: a red run that dies on a missing package is "could not run"."""

import sys
import unittest
from pathlib import Path

from packleader import verify as verify_mod
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_verify import (
    _BASE_F,
    _ROUND_F,
    _open_round,
    _redbase_paths,
    _verify,
    _write_config,
)
from tests.test_remote_verify import (
    _cap_run,
    _open_remote,
    _patched_jobs,
    _patched_remote,
    _red_pairs,
)


MSG = (
    "FAIL red-on-base could not run: package 'ws' is not installed "
    "where the base tests ran"
)


def write_test(repo, line):
    """Write tests/test_a.py that prints `line` and exits 1."""
    path = Path(repo) / "tests" / "test_a.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "import sys\nprint(" + repr(line) + ")\nsys.exit(1)\n",
        encoding="utf-8",
        newline="\n",
    )


class MissingPackageTest(unittest.TestCase):
    def test_bl145a_t1_missing_package(self):
        self.assertEqual(
            verify_mod._missing_package(
                b"Error [ERR_MODULE_NOT_FOUND]: "
                b"Cannot find package 'ws' imported from /r/h.mjs\n"
            ),
            "ws",
        )
        self.assertEqual(
            verify_mod._missing_package(
                b"Error: Cannot find module '@scope/pkg'\nRequire stack:\n"
            ),
            "@scope/pkg",
        )

    def test_bl145a_t2_not_a_package(self):
        for raw in (
            b"Error: Cannot find module './lib/x.js'",
            b"Error [ERR_MODULE_NOT_FOUND]: "
            b"Cannot find module '/srv/app/x.mjs' imported from /srv/app/t.mjs",
            b"Error: Cannot find module 'C:\\app\\x.js'",
            b"ModuleNotFoundError: No module named 'newmod'",
            b"",
            None,
        ):
            self.assertIsNone(verify_mod._missing_package(raw), raw)


class RedCouldNotRunLocalTest(unittest.TestCase):
    def _local_run(self, tmp, line):
        test_cmd = '"%s" {tests}' % sys.executable
        ctx = _open_round(
            tmp,
            brief_text="# brief\n\n- T1 do the thing\n",
            report_text="done\n",
            base_a=_BASE_F,
        )
        _write_config(ctx["root"], test_cmd=test_cmd)
        (ctx["repo"] / "a.py").write_text(
            _ROUND_F, encoding="utf-8", newline="\n"
        )
        write_test(ctx["repo"], line)
        return ctx, _verify(ctx)

    def test_bl145a_t3_local_could_not_run(self):
        with temp_dir(prefix="pl-test-bl145a-t3-") as tmp:
            ctx, (code, out, err) = self._local_run(
                tmp,
                "Error [ERR_MODULE_NOT_FOUND]: "
                "Cannot find package 'ws' imported from /x/h.mjs",
            )
            self.assertEqual(code, 1, out + err)
            self.assertIn(MSG, out)
            self.assertNotIn("red-on-base: ok", out)
            self.assertTrue(
                any(
                    line.startswith("  | ")
                    and "Cannot find package" in line
                    for line in out.splitlines()
                ),
                out,
            )
            data = state.load(ctx["batch"])
            step = data["members"]["app"]["rounds"][0]["steps"]["verify"]
            self.assertEqual(step["red_on_base"], {"rc": 1, "ok": False})
            self.assertEqual(_redbase_paths(tmp), [])

    def test_bl145a_t5_local_python_missing_module_is_red(self):
        with temp_dir(prefix="pl-test-bl145a-t5-") as tmp:
            ctx, (code, out, err) = self._local_run(
                tmp, "ModuleNotFoundError: No module named 'newmod'"
            )
            self.assertIn("red-on-base: ok (rc 1)", out, out + err)
            self.assertNotIn("could not run", out)


class RedCouldNotRunHostTest(unittest.TestCase):
    def test_bl145a_t4_host_could_not_run(self):
        with temp_dir(prefix="pl-test-bl145a-t4-") as tmp:
            root, batch = _open_remote(tmp)
            with _patched_remote(_red_pairs()), _patched_jobs(
                output_text="Error [ERR_MODULE_NOT_FOUND]: "
                "Cannot find package 'ws' imported from /x/h.mjs\n"
            ):
                code, out, err = _cap_run(root, batch)
            self.assertEqual(code, 1, out + err)
            self.assertIn(MSG, out)
            self.assertNotIn("red-on-base: ok", out)


if __name__ == "__main__":
    unittest.main()
