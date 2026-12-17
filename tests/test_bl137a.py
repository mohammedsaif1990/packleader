"""BL-137a: `pl verify` honours CRLF base files; `pl round` prechecks CR."""

import os
import shutil
import subprocess
import types
import unittest
from pathlib import Path
from unittest import mock

from packleader import config
from packleader import remote_git
from packleader import round_cmd as round_cmd_mod
from packleader import verify as verify_mod
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_round_cmd import _gates_config
from tests.test_verify import _git, _open_round, _run, _verify, _write_config


class CrlfBaseTest(unittest.TestCase):
    def test_bl137a_t1_crlf_base_exempt(self):
        with temp_dir(prefix="pl-test-bl137a-t1-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
                base_a="x = 1\r\n",
            )
            (ctx["repo"] / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("added line ends with CR", out)
            self.assertTrue(out.endswith("verify: ok\n"), out)

    def test_bl137a_t2_untracked_never_exempt(self):
        with temp_dir(prefix="pl-test-bl137a-t2-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            (ctx["repo"] / "b.py").write_bytes(b"y = 1\r\n")
            code, out, err = _verify(ctx)
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL b.py: added line ends with CR", out)

    def test_bl137a_t3_round_stops_before_gates(self):
        with temp_dir(prefix="pl-test-bl137a-t3-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            _gates_config(ctx["root"], ["unit"])
            (ctx["repo"] / "a.py").write_bytes(b"x = 2\r\n")
            started = mock.Mock(return_value=2)
            with mock.patch.object(round_cmd_mod.gate, "start", new=started):
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "m",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAIL a.py: added line ends with CR", out)
            hint_lines = [
                line for line in out.splitlines()
                if line.startswith("HINT added lines end with CR")
            ]
            self.assertTrue(hint_lines, out)
            self.assertEqual(
                out.splitlines()[-1],
                "round: stopped at line endings (rc 1)", out,
            )
            started.assert_not_called()

    def test_bl137a_t4_crlf_base_not_stopped_early(self):
        with temp_dir(prefix="pl-test-bl137a-t4-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
                base_a="x = 1\r\n",
            )
            _gates_config(ctx["root"], ["unit"])
            (ctx["repo"] / "a.py").write_bytes(b"x = 2\r\n")
            started = mock.Mock(return_value=2)
            with mock.patch.object(round_cmd_mod.gate, "start", new=started):
                code, out, err = _run(
                    ["round", ctx["batch"], "-m", "m",
                     "--root", ctx["root"]]
                )
            self.assertEqual(code, 2, out + err)
            self.assertEqual(started.call_count, 1, out)
            self.assertEqual(
                out.splitlines()[-1],
                "round: stopped at gates (rc 2)", out,
            )

    def test_bl137a_t5_precheck_guards(self):
        with temp_dir(prefix="pl-test-bl137a-t5-") as tmp:
            ctx = _open_round(
                tmp, brief_text="brief\n", report_text="done\n",
            )
            loaded = config.load(ctx["root"])
            remote_rnd = {
                "host": "box", "worktree": "/x", "base_sha": "a" * 40,
            }
            self.assertEqual(
                verify_mod.cr_precheck(loaded, remote_rnd), []
            )
            (ctx["repo"] / "a.py").write_bytes(b"x = 2\r\n")
            _write_config(ctx["root"], '[verify]\neol = "off"\n')
            loaded = config.load(ctx["root"])
            data = state.load(ctx["batch"])
            rnd = data["members"]["app"]["rounds"][0]
            self.assertEqual(verify_mod.cr_precheck(loaded, rnd), [])

    def test_bl137a_t6_remote_drops_crlf_base(self):
        if not (shutil.which("bash") and shutil.which("git")):
            self.skipTest("needs bash and git")
        if os.name == "nt":
            self.skipTest("Git for Windows awk and grep drop CR in text mode")
        with temp_dir(prefix="pl-test-bl137a-t6-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "core.autocrlf", "false")
            _git(repo, "config", "user.email", "bl137a@example.com")
            _git(repo, "config", "user.name", "BL137a")
            (repo / "lf.txt").write_bytes(b"a\n")
            (repo / "crlf.txt").write_bytes(b"a\r\n")
            _git(repo, "add", "lf.txt", "crlf.txt")
            _git(repo, "commit", "-m", "base")
            base_sha = _git(repo, "rev-parse", "HEAD").strip()
            (repo / "lf.txt").write_bytes(b"a\nb\r\n")
            (repo / "crlf.txt").write_bytes(b"a\r\nb\r\n")
            _git(repo, "add", "lf.txt", "crlf.txt")
            _git(repo, "commit", "-m", "new")
            new_sha = _git(repo, "rev-parse", "HEAD").strip()

            def _fake_bash(host, text):
                proc = subprocess.run(
                    ["bash", "-c", text],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                )
                return proc.stdout.decode("utf-8")

            host = types.SimpleNamespace(
                os="linux", name="box", ssh="box",
            )
            with mock.patch(
                "packleader.remote_git._remote", _fake_bash,
            ):
                found = remote_git.cr_paths(
                    host, repo.as_posix(), base_sha, new_sha,
                )
            self.assertEqual(found, ["lf.txt"])


if __name__ == "__main__":
    unittest.main()
