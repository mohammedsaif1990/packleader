"""`pl commit` accepts gates whose tree differs only in line endings (BL-134a)."""

import unittest
from unittest import mock

from packleader import commit as commit_mod
from packleader import fingerprint
from packleader.jobs import JobState
from tests.support import temp_dir
from tests.test_commit import (
    _commit,
    _set_gate_jobs,
    _set_verify_ok,
    _write_config_gates,
)
from tests.test_verify import _open_round, _write_config


class EndingsOnlyAfterGateTest(unittest.TestCase):
    def test_t1_endings_only_accepted(self):
        with temp_dir(prefix="pl-test-bl134a-t1-") as tmp:
            ctx = _open_round(tmp)
            _write_config_gates(ctx["root"])
            repo = ctx["repo"]
            (repo / "a.py").write_bytes(b"x = 2\r\n")
            gate_tree = fingerprint.tree_fingerprint(repo)
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            now = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=now)
            _set_gate_jobs(
                ctx, {"unit": "j-unit-1"}, trees={"unit": gate_tree}
            )
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 0, out + err)
            self.assertIn("commit: ok", out)
            self.assertIn(
                "NOTE gate unit ran on a tree that differs "
                "only in line endings; accepted",
                out,
            )

    def test_t2_real_change_refused(self):
        with temp_dir(prefix="pl-test-bl134a-t2-") as tmp:
            ctx = _open_round(tmp)
            _write_config_gates(ctx["root"])
            repo = ctx["repo"]
            (repo / "a.py").write_bytes(b"x = 3\r\n")
            gate_tree = fingerprint.tree_fingerprint(repo)
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            now = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=now)
            _set_gate_jobs(
                ctx, {"unit": "j-unit-1"}, trees={"unit": gate_tree}
            )
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1, out + err)
            self.assertIn(
                "REFUSED gate unit ran on an older tree "
                "(changed after the gate; run pl gate unit again)",
                out,
            )
            self.assertNotIn("NOTE gate unit", out)

    def test_t3_verify_stays_exact(self):
        with temp_dir(prefix="pl-test-bl134a-t3-") as tmp:
            ctx = _open_round(tmp)
            _write_config_gates(ctx["root"])
            repo = ctx["repo"]
            (repo / "a.py").write_bytes(b"x = 2\r\n")
            crlf_tree = fingerprint.tree_fingerprint(repo)
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            now = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=crlf_tree)
            _set_gate_jobs(
                ctx, {"unit": "j-unit-1"}, trees={"unit": now}
            )
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 0, ""),
            ):
                code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 1, out + err)
            self.assertIn("REFUSED verify ran on an older tree", out)

    def test_t4_one_diff_per_recorded_tree(self):
        with temp_dir(prefix="pl-test-bl134a-t4-") as tmp:
            ctx = _open_round(tmp)
            _write_config(
                ctx["root"],
                verify_extra=(
                    "[members.app.gates]\nunit = \"x\"\nlint = \"y\"\n"
                ),
            )
            repo = ctx["repo"]
            (repo / "a.py").write_bytes(b"x = 2\r\n")
            gate_tree = fingerprint.tree_fingerprint(repo)
            (repo / "a.py").write_text(
                "x = 2\n", encoding="utf-8", newline="\n"
            )
            now = fingerprint.tree_fingerprint(repo)
            _set_verify_ok(ctx, tree=now)
            _set_gate_jobs(
                ctx,
                {"unit": "j-unit-1", "lint": "j-lint-1"},
                trees={"unit": gate_tree, "lint": gate_tree},
            )
            with mock.patch.object(
                commit_mod.jobs, "state",
                return_value=JobState("DONE", 0, ""),
            ):
                with mock.patch.object(
                    commit_mod, "_git_bytes",
                    wraps=commit_mod._git_bytes,
                ) as git_spy:
                    code, out, err = _commit(ctx, "-m", "m")
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "NOTE gate unit ran on a tree that differs "
                "only in line endings; accepted",
                out,
            )
            self.assertIn(
                "NOTE gate lint ran on a tree that differs "
                "only in line endings; accepted",
                out,
            )
            flagged = [
                call
                for call in git_spy.call_args_list
                if "--ignore-cr-at-eol" in call[0]
            ]
            self.assertEqual(len(flagged), 1)


if __name__ == "__main__":
    unittest.main()
