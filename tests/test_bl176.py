"""BL-176: line endings are checked as git stores them, `pl implement` rewrites CRLF."""

import os
import unittest
from unittest import mock

from packleader import fingerprint
from packleader import round_cmd as round_cmd_mod
from packleader.agents.fallback import RoleResult
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_round_cmd import _gates_config
from tests.test_verify import _git, _open_round, _run, _verify, _write_config


def _crlf_round(tmp, autocrlf):
    ctx = _open_round(
        tmp, report_text="done\n", base_a="x = 1\ny = 2\nz = 3\n",
    )
    _git(ctx["repo"], "config", "core.autocrlf", autocrlf)
    _write_config(ctx["root"], '[roles.implementer]\nagent = "claude"\n')
    (ctx["repo"] / "a.py").write_bytes(b"x = 1\r\ny = 5\r\nz = 3\r\n")
    (ctx["repo"] / "new.py").write_bytes(b"n = 1\r\n")
    (ctx["repo"] / "run.bat").write_bytes(b"echo 1\r\n")
    return ctx


def _bytes(ctx):
    repo = ctx["repo"]
    return {
        "a.py": (repo / "a.py").read_bytes(),
        "new.py": (repo / "new.py").read_bytes(),
        "run.bat": (repo / "run.bat").read_bytes(),
    }


def _role_run(ctx):
    from packleader import implement

    done = RoleResult("DONE", "claude", "m", "done by claude", ())
    with mock.patch.object(
        implement.fallback, "run_role", return_value=done,
    ):
        return _run(
            ["_role-run", ctx["batch"], "app", "1",
             "--root", ctx["root"]]
        )


class Bl176Test(unittest.TestCase):
    def test_bl176_t1_verify_reads_what_git_would_store(self):
        with temp_dir(prefix="pl-test-bl176-t1-") as tmp:
            ctx = _crlf_round(tmp, "true")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn("verify app r1: 3 files, +3 -1", out)
            self.assertNotIn("ends with CR", out)
            self.assertEqual(
                (ctx["repo"] / "new.py").read_bytes(), b"n = 1\r\n",
            )

    def test_bl176_t2_round_goes_on_to_the_gates(self):
        with temp_dir(prefix="pl-test-bl176-t2-") as tmp:
            ctx = _crlf_round(tmp, "true")
            _gates_config(ctx["root"], ["unit"])
            with mock.patch.object(
                round_cmd_mod.gate, "start", return_value=2,
            ) as started:
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "msg",
                     "--root", ctx["root"]]
                )
            self.assertEqual(started.call_count, 1)
            self.assertEqual(code, 2, out + err)
            self.assertIn("round: stopped at gates", out)

    def test_bl176_t3_implement_rewrites_with_lf(self):
        with temp_dir(prefix="pl-test-bl176-t3-") as tmp:
            ctx = _crlf_round(tmp, "false")
            code, out, err = _role_run(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "line endings: CRLF rewritten with LF in a.py, new.py",
                out,
            )
            data = _bytes(ctx)
            self.assertEqual(data["a.py"], b"x = 1\ny = 5\nz = 3\n")
            self.assertEqual(data["new.py"], b"n = 1\n")
            self.assertEqual(data["run.bat"], b"echo 1\r\n")
        with self.subTest(autocrlf="true"):
            with temp_dir(prefix="pl-test-bl176-t3b-") as tmp:
                ctx = _crlf_round(tmp, "true")
                code, out, err = _role_run(ctx)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("line endings:", out)
                data = _bytes(ctx)
                self.assertEqual(
                    data["a.py"], b"x = 1\r\ny = 5\r\nz = 3\r\n",
                )
                self.assertEqual(data["new.py"], b"n = 1\r\n")
                self.assertEqual(data["run.bat"], b"echo 1\r\n")
        with self.subTest(eol="off"):
            with temp_dir(prefix="pl-test-bl176-t3c-") as tmp:
                ctx = _crlf_round(tmp, "false")
                _write_config(
                    ctx["root"],
                    '[roles.implementer]\nagent = "claude"\n'
                    '[verify]\neol = "off"\n',
                )
                code, out, err = _role_run(ctx)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("line endings:", out)
                data = _bytes(ctx)
                self.assertEqual(
                    data["a.py"], b"x = 1\r\ny = 5\r\nz = 3\r\n",
                )
                self.assertEqual(data["new.py"], b"n = 1\r\n")
                self.assertEqual(data["run.bat"], b"echo 1\r\n")

    def test_bl176_t4_accept_rewrites_with_lf(self):
        with temp_dir(prefix="pl-test-bl176-t4-") as tmp:
            ctx = _crlf_round(tmp, "false")
            data = state.load(ctx["batch"])
            state.set_step(
                data, "app", 1, "implement",
                outcome="FAILED", job="j-1", detail="timeout",
            )
            state.save(ctx["batch"], data)
            code, out, err = _run(
                ["implement", ctx["batch"], "--root", ctx["root"],
                 "--accept"]
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn(
                "line endings: CRLF rewritten with LF in a.py, new.py",
                out,
            )
            self.assertEqual(
                (ctx["repo"] / "new.py").read_bytes(), b"n = 1\n",
            )

    def test_bl176_t5_stored_tree_is_what_a_commit_stores(self):
        with temp_dir(prefix="pl-test-bl176-t5-") as tmp:
            ctx = _crlf_round(tmp, "true")
            _git(ctx["repo"], "config", "core.safecrlf", "true")
            (ctx["repo"] / ".gitattributes").write_bytes(
                b"new.py -text\n",
            )
            index_file = ctx["repo"] / ".git" / "index"
            before = index_file.read_bytes()
            tree, msg = fingerprint.stored_tree(ctx["repo"])
            self.assertEqual(msg, "")
            self.assertIsNotNone(tree)
            self.assertEqual(index_file.read_bytes(), before)
            self.assertNotEqual(
                tree, fingerprint.tree_fingerprint(ctx["repo"]),
            )
            _git(ctx["repo"], "config", "core.safecrlf", "false")
            _git(ctx["repo"], "add", "-A")
            _git(ctx["repo"], "commit", "-q", "-m", "new")
            head = _git(
                ctx["repo"], "rev-parse", "HEAD^{tree}",
            ).strip()
            self.assertEqual(tree, head)
            missing, mmsg = fingerprint.stored_tree(
                os.path.join(tmp, "no-such-dir"),
            )
            self.assertIsNone(missing)
            self.assertTrue(mmsg)

    def test_bl176_t6_new_file_is_not_away_from_cited_lines(self):
        with temp_dir(prefix="pl-test-bl176-t6-") as tmp:
            ctx = _open_round(
                tmp,
                brief_text="Change `a.py:2`, create `new.py:40-60`.\n",
                report_text="done\n",
                base_a="x = 1\ny = 2\nz = 3\n",
            )
            (ctx["repo"] / "a.py").write_bytes(b"x = 1\ny = 5\nz = 3\n")
            (ctx["repo"] / "new.py").write_bytes(b"n = 1\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("FLAG ", out)


if __name__ == "__main__":
    unittest.main()
