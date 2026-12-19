"""Stop hook (`pl nag`) tests for BL-38."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from packleader import cli, nag, rules, status
from tests.support import temp_dir


T1_BACKLOG = "- [x] done one\n- [ ] alpha\n- [ ] beta\n"


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


@contextlib.contextmanager
def _nag_env(**overrides):
    with mock.patch.dict(os.environ):
        os.environ["PACKLEADER_NO_FOOTER"] = "1"
        os.environ.pop("PACKLEADER_BACKLOG", None)
        os.environ.pop("PACKLEADER_NO_NAG", None)
        os.environ.pop("PACKLEADER_NO_HOOK", None)
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("PACKLEADER_NAG_MODEL", None)
        for key, value in overrides.items():
            if value == "":
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield


def _block_payload(out_text):
    lines = out_text.strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["decision"] == "block"
    return payload


class BlockTest(unittest.TestCase):
    def test_bl38_t1_block(self):
        with temp_dir(prefix="pl-test-nag-t1-") as tmp:
            with temp_dir(prefix="pl-test-nag-t1home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T1_BACKLOG)
                stream = io.StringIO(
                    json.dumps({"session_id": "s1", "cwd": tmp})
                )
                out = io.StringIO()
                with _nag_env():
                    code = nag.run(stream, home=htmp, out=out)
                self.assertEqual(code, 0)
                text = out.getvalue()
                self.assertTrue(text.endswith("\n"))
                payload = _block_payload(text)
                self.assertIn("- alpha", payload["reason"])
                self.assertIn("- beta", payload["reason"])
                self.assertNotIn("done one", payload["reason"])
                self.assertFalse(os.path.exists(os.path.join(tmp, ".packleader")))


class NoBlockTest(unittest.TestCase):
    def test_bl38_t2_no_block_reasons(self):
        with temp_dir(prefix="pl-test-nag-t2-") as tmp:
            with temp_dir(prefix="pl-test-nag-t2home-") as htmp:
                good = os.path.join(tmp, "good")
                os.mkdir(good)
                _write(os.path.join(good, "BACKLOG.md"), T1_BACKLOG)
                bare = os.path.join(tmp, "bare")
                os.mkdir(bare)
                noleft = os.path.join(tmp, "noleft")
                os.mkdir(noleft)
                _write(
                    os.path.join(noleft, "BACKLOG.md"),
                    "just notes\n- [x] all done\n",
                )
                cases = [
                    (
                        "stop_hook_active",
                        good,
                        json.dumps(
                            {
                                "session_id": "s1",
                                "cwd": good,
                                "stop_hook_active": True,
                            }
                        ),
                        {},
                    ),
                    (
                        "no_nag_env",
                        good,
                        json.dumps({"session_id": "s1", "cwd": good}),
                        {"PACKLEADER_NO_NAG": "1"},
                    ),
                    (
                        "missing_backlog",
                        bare,
                        json.dumps({"session_id": "s1", "cwd": bare}),
                        {},
                    ),
                    (
                        "no_open_items",
                        noleft,
                        json.dumps({"session_id": "s1", "cwd": noleft}),
                        {},
                    ),
                    ("bad_json", good, "not json", {}),
                    ("empty_stdin", good, "", {}),
                    ("json_array", good, "[]", {}),
                    (
                        "bad_session_id",
                        good,
                        json.dumps({"session_id": "../x", "cwd": good}),
                        {},
                    ),
                    (
                        "missing_session_id",
                        good,
                        json.dumps({"cwd": good}),
                        {},
                    ),
                ]
                for name, root, stdin_text, extra in cases:
                    with self.subTest(name):
                        out = io.StringIO()
                        with _nag_env(**extra):
                            code = nag.run(
                                io.StringIO(stdin_text), home=htmp, out=out
                            )
                        self.assertEqual(code, 0)
                        self.assertEqual(out.getvalue(), "")


class OngoingTest(unittest.TestCase):
    def test_bl38_t3_ongoing_job_parallel_block(self):
        with temp_dir(prefix="pl-test-nag-t3-") as tmp:
            with temp_dir(prefix="pl-test-nag-t3home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T1_BACKLOG)
                os.makedirs(os.path.join(tmp, ".packleader", "jobs"))
                fake = {
                    "done": [],
                    "ongoing": [{"id": "j1"}],
                    "left": [],
                    "done_older": 0,
                    "show_left": False,
                }
                with _nag_env():
                    with mock.patch(
                        "packleader.status.collect", return_value=fake
                    ) as mocked:
                        out = io.StringIO()
                        code = nag.run(
                            io.StringIO(
                                json.dumps({"session_id": "s1", "cwd": tmp})
                            ),
                            home=htmp,
                            out=out,
                        )
                self.assertEqual(code, 0)
                payload = _block_payload(out.getvalue())
                self.assertTrue(
                    payload["reason"].startswith(
                        "Packleader: a job or background task is running"
                    )
                )
                mocked.assert_called_once_with(tmp, peek=True)


class CapTest(unittest.TestCase):
    def test_bl38_t4_cap_and_reset_on_change(self):
        with temp_dir(prefix="pl-test-nag-t4-") as tmp:
            with temp_dir(prefix="pl-test-nag-t4home-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, T1_BACKLOG)
                payload = json.dumps({"session_id": "s1", "cwd": tmp})
                seen = []
                with _nag_env():
                    for _ in range(3):
                        out = io.StringIO()
                        code = nag.run(
                            io.StringIO(payload), home=htmp, out=out
                        )
                        seen.append((code, out.getvalue()))
                for code, text in seen[:2]:
                    self.assertEqual(code, 0)
                    self.assertEqual(
                        _block_payload(text)["decision"], "block"
                    )
                self.assertEqual(seen[2][0], 0)
                self.assertEqual(seen[2][1], "")
                _write(backlog, T1_BACKLOG + "- [ ] gamma\n")
                with _nag_env():
                    out = io.StringIO()
                    code = nag.run(io.StringIO(payload), home=htmp, out=out)
                self.assertEqual(code, 0)
                reason = _block_payload(out.getvalue())["reason"]
                self.assertIn("- gamma", reason)
                state = json.loads(
                    Path(htmp, ".packleader", "nag", "s1.json").read_text(
                        encoding="utf-8"
                    )
                )
                self.assertEqual(state["count"], 1)


class BacklogEnvTest(unittest.TestCase):
    def test_bl38_t5_backlog_env_outside_root(self):
        with temp_dir(prefix="pl-test-nag-t5-") as tmp:
            with temp_dir(prefix="pl-test-nag-t5home-") as htmp:
                with temp_dir(prefix="pl-test-nag-t5out-") as other:
                    outside = os.path.join(other, "notes.md")
                    _write(outside, "- [ ] outer item\n")
                    stream = io.StringIO(
                        json.dumps({"session_id": "s9", "cwd": tmp})
                    )
                    out = io.StringIO()
                    with _nag_env(PACKLEADER_BACKLOG=outside):
                        code = nag.run(stream, home=htmp, out=out)
                    self.assertEqual(code, 0)
                    payload = _block_payload(out.getvalue())
                    self.assertIn("- outer item", payload["reason"])
                    self.assertIn(outside, payload["reason"])


class NagHookTest(unittest.TestCase):
    def test_bl38_t6_ensure_nag_hook(self):
        with temp_dir(prefix="pl-test-nag-t6a-") as tmp:
            home = Path(tmp)
            with mock.patch("pathlib.Path.home", return_value=home):
                self.assertEqual(rules.ensure_nag_hook(), "skipped")
                self.assertFalse((home / ".claude").exists())
        with temp_dir(prefix="pl-test-nag-t6b-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                self.assertEqual(rules.ensure_hook(), "added")
                self.assertEqual(rules.ensure_nag_hook(), "added")
                settings = home / ".claude" / "settings.json"
                data = json.loads(
                    _read_bytes(settings).decode("utf-8")
                )
                starts = data["hooks"]["SessionStart"]
                self.assertEqual(
                    starts[0]["hooks"][0]["command"], "pl rules show"
                )
                self.assertEqual(
                    data["hooks"]["Stop"][0]["hooks"][0],
                    {
                        "type": "command",
                        "command": "pl nag || exit 0",
                        "timeout": 120,
                    },
                )
                before = _read_bytes(settings)
                self.assertEqual(rules.ensure_nag_hook(), "present")
                self.assertEqual(_read_bytes(settings), before)
        with temp_dir(prefix="pl-test-nag-t6c-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            settings = home / ".claude" / "settings.json"
            with mock.patch("pathlib.Path.home", return_value=home):
                _write(settings, "{oops")
                before = _read_bytes(settings)
                self.assertEqual(rules.ensure_nag_hook(), "skipped")
                self.assertEqual(_read_bytes(settings), before)


class EntryTest(unittest.TestCase):
    def test_bl38_t7_entry_registers_both_hooks(self):
        with temp_dir(prefix="pl-test-nag-t7-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                with _nag_env():
                    with mock.patch.object(cli.install_check, "status", return_value="release"):
                        out, err = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(out):
                            with contextlib.redirect_stderr(err):
                                code = cli.entry(["rules", "show"])
                self.assertEqual(code, 0)
                settings = home / ".claude" / "settings.json"
                data = json.loads(
                    _read_bytes(settings).decode("utf-8")
                )
                self.assertEqual(
                    data["hooks"]["SessionStart"][0]["hooks"][0]["command"],
                    "pl rules show",
                )
                self.assertEqual(
                    data["hooks"]["Stop"][0]["hooks"][0],
                    {
                        "type": "command",
                        "command": "pl nag || exit 0",
                        "timeout": 120,
                    },
                )
                err_text = err.getvalue()
                self.assertLess(
                    err_text.index("added a SessionStart hook"),
                    err_text.index("added a Stop hook"),
                )
        with temp_dir(prefix="pl-test-nag-t7b-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            with mock.patch("pathlib.Path.home", return_value=home):
                with _nag_env(PACKLEADER_NO_HOOK="1"):
                    with mock.patch.object(cli.install_check, "status", return_value="release"):
                        out, err = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(out):
                            with contextlib.redirect_stderr(err):
                                code = cli.entry(["rules", "show"])
                    self.assertEqual(code, 0)
                self.assertFalse(
                    (home / ".claude" / "settings.json").exists()
                )


class ReadLeftTest(unittest.TestCase):
    def test_bl38_t8_read_left_matches_collect(self):
        with temp_dir(prefix="pl-test-nag-t8-") as tmp:
            backlog = os.path.join(tmp, "BACKLOG.md")
            _write(backlog, T1_BACKLOG)
            self.assertEqual(
                status.read_left(backlog),
                status.collect(tmp, peek=True, backlog=backlog)["left"],
            )
            missing = os.path.join(tmp, "nope.md")
            self.assertEqual(
                status.read_left(missing),
                status.collect(tmp, peek=True, backlog=missing)["left"],
            )
            self.assertTrue(
                status.read_left(missing)[0].startswith("left: cannot read")
            )


class CliNagTest(unittest.TestCase):
    def test_bl38_t9_cli_nag_blocks(self):
        with temp_dir(prefix="pl-test-nag-t9-") as tmp:
            with temp_dir(prefix="pl-test-nag-t9home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T1_BACKLOG)
                stdin_text = json.dumps({"session_id": "s1", "cwd": tmp})
                with mock.patch(
                    "pathlib.Path.home", return_value=Path(htmp)
                ):
                    with _nag_env():
                        with mock.patch.object(
                            sys, "stdin", io.StringIO(stdin_text)
                        ):
                            out = io.StringIO()
                            with contextlib.redirect_stdout(out):
                                code = cli.main(["nag"])
                self.assertEqual(code, 0)
                payload = _block_payload(out.getvalue())
                self.assertIn("- alpha", payload["reason"])


class OldCommandTest(unittest.TestCase):
    def test_bl38_t10_old_command_present(self):
        with temp_dir(prefix="pl-test-nag-t10-") as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            settings = home / ".claude" / "settings.json"
            _write(
                settings,
                json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "pl nag",
                                            "timeout": 120,
                                        }
                                    ]
                                }
                            ]
                        }
                    },
                    indent=2,
                )
                + "\n",
            )
            with mock.patch("pathlib.Path.home", return_value=home):
                before = _read_bytes(settings)
                self.assertEqual(rules.ensure_nag_hook(), "present")
                self.assertEqual(_read_bytes(settings), before)


if __name__ == "__main__":
    unittest.main()
