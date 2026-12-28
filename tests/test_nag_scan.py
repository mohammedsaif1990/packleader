"""OS-scheduled idle-session scan tests (BL-39)."""

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from packleader import cli, nag
from packleader import nag_scan
from tests.support import temp_dir


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


@contextlib.contextmanager
def _nag_env(**overrides):
    with mock.patch.dict(os.environ):
        os.environ.pop("PACKLEADER_BACKLOG", None)
        os.environ.pop("PACKLEADER_NO_NAG", None)
        os.environ.pop("PACKLEADER_NO_HOOK", None)
        for key, value in overrides.items():
            os.environ[key] = value
        yield


def _transcript(path, cwd, mtime):
    _write(path, json.dumps({"type": "user", "cwd": cwd}) + "\n")
    os.utime(path, (mtime, mtime))


def _scan(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(err):
            code = cli.main(argv)
    return (code, out.getvalue(), err.getvalue())


def _ok_run(*args, **kwargs):
    argv = args[0] if args else kwargs.get("args", [])
    return subprocess.CompletedProcess(argv, 0, "", "")


class T1IdleSessionLineTest(unittest.TestCase):
    def test_bl39_t1_idle_session_line(self):
        with temp_dir(prefix="pl-test-nag-scan-t1-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t1home-") as htmp:
                _write(
                    os.path.join(tmp, "BACKLOG.md"),
                    "- [ ] alpha | pl | P2 | lean\n- [ ] beta\n",
                )
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                path = os.path.join(proj, "s1.jsonl")
                _transcript(path, tmp, time.time() - 3600)
                out = io.StringIO()
                with _nag_env():
                    code = nag_scan.run_scan(htmp, out=out)
                self.assertEqual(code, 0)
                self.assertEqual(
                    out.getvalue(),
                    "IDLE proj-a 60m open=2 next=alpha | pl | P2 | lean\n",
                )


class T2SkippedTest(unittest.TestCase):
    def test_bl39_t2_active_old_and_disabled_skipped(self):
        with temp_dir(prefix="pl-test-nag-scan-t2-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t2home-") as htmp:
                _write(
                    os.path.join(tmp, "BACKLOG.md"),
                    "- [ ] alpha | pl | P2 | lean\n- [ ] beta\n",
                )
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                path = os.path.join(proj, "s1.jsonl")
                _transcript(path, tmp, time.time() - 60)
                out = io.StringIO()
                with _nag_env():
                    code = nag_scan.run_scan(htmp, out=out)
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "NONE\n")
                _transcript(path, tmp, time.time() - 25 * 3600)
                out = io.StringIO()
                with _nag_env():
                    code = nag_scan.run_scan(
                        htmp, max_age_hours=24, out=out
                    )
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "NONE\n")
                _transcript(path, tmp, time.time() - 3600)
                out = io.StringIO()
                with _nag_env(PACKLEADER_NO_NAG="1"):
                    code = nag_scan.run_scan(htmp, out=out)
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "NONE\n")


class T3SkipRulesTest(unittest.TestCase):
    def test_bl39_t3_skip_rules(self):
        with temp_dir(prefix="pl-test-nag-scan-t3-") as tmp:
            cases = ["no-cwd", "no-backlog", "done-only", "backlog-dir", "busy"]
            for name in cases:
                with self.subTest(name):
                    with temp_dir(prefix="pl-test-nag-scan-t3home-") as htmp:
                        cwd = os.path.join(tmp, name)
                        os.makedirs(cwd, exist_ok=True)
                        proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                        os.makedirs(proj)
                        path = os.path.join(proj, "s1.jsonl")
                        moment = time.time() - 3600
                        if name == "no-cwd":
                            _write(path, json.dumps({"type": "user"}) + "\n")
                            os.utime(path, (moment, moment))
                        elif name == "no-backlog":
                            _transcript(path, cwd, moment)
                        elif name == "done-only":
                            _write(os.path.join(cwd, "BACKLOG.md"), "- [x] done\n")
                            _transcript(path, cwd, moment)
                        elif name == "backlog-dir":
                            os.makedirs(os.path.join(cwd, "BACKLOG.md"), exist_ok=True)
                            _transcript(path, cwd, moment)
                        else:
                            _write(os.path.join(cwd, "BACKLOG.md"), "- [ ] alpha\n")
                            stamp = datetime.now(timezone.utc).isoformat().replace(
                                "+00:00", "Z"
                            )
                            _write(
                                path,
                                json.dumps({"type": "user", "cwd": cwd}) + "\n"
                                + json.dumps(
                                    {
                                        "type": "user",
                                        "timestamp": stamp,
                                        "toolUseResult": {
                                            "backgroundTaskId": "b1",
                                            "backgroundOutputPath": "out.log",
                                        },
                                        "message": {"role": "user", "content": "launch"},
                                    }
                                )
                                + "\n",
                            )
                            os.utime(path, (moment, moment))
                        out = io.StringIO()
                        with _nag_env():
                            code = nag_scan.run_scan(htmp, out=out)
                        self.assertEqual(code, 0)
                        self.assertEqual(out.getvalue(), "NONE\n")


class T4JobsTest(unittest.TestCase):
    def test_bl39_t4_running_job_and_no_folder_created(self):
        with temp_dir(prefix="pl-test-nag-scan-t4-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t4home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                path = os.path.join(proj, "s1.jsonl")
                _transcript(path, tmp, time.time() - 3600)
                os.makedirs(os.path.join(tmp, ".packleader", "jobs"))
                with mock.patch(
                    "packleader.status.collect",
                    return_value={"ongoing": [{"id": "j1"}]},
                ):
                    out = io.StringIO()
                    with _nag_env():
                        code = nag_scan.run_scan(htmp, out=out)
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "NONE\n")
                with mock.patch(
                    "packleader.status.collect",
                    return_value={"ongoing": []},
                ):
                    out = io.StringIO()
                    with _nag_env():
                        code = nag_scan.run_scan(htmp, out=out)
                self.assertEqual(code, 0)
                self.assertTrue(out.getvalue().startswith("IDLE proj-a "))
        with temp_dir(prefix="pl-test-nag-scan-t4b-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t4bhome-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                path = os.path.join(proj, "s1.jsonl")
                _transcript(path, tmp, time.time() - 3600)
                with mock.patch("packleader.status.collect") as collected:
                    out = io.StringIO()
                    with _nag_env():
                        code = nag_scan.run_scan(htmp, out=out)
                self.assertEqual(code, 0)
                self.assertTrue(out.getvalue().startswith("IDLE proj-a "))
                self.assertFalse(collected.called)
                self.assertFalse(
                    os.path.isdir(os.path.join(tmp, ".packleader", "jobs"))
                )


class T5SortCutTest(unittest.TestCase):
    def test_bl39_t5_sort_and_cut(self):
        with temp_dir(prefix="pl-test-nag-scan-t5a-") as tmpa:
            with temp_dir(prefix="pl-test-nag-scan-t5b-") as tmpb:
                with temp_dir(prefix="pl-test-nag-scan-t5home-") as htmp:
                    long_text = "y" * 120
                    lines = ["- [ ] " + long_text] + [
                        "- [ ] item%d" % index for index in range(6)
                    ]
                    _write(os.path.join(tmpa, "BACKLOG.md"), "\n".join(lines) + "\n")
                    _write(os.path.join(tmpb, "BACKLOG.md"), "- [ ] other\n")
                    for proj_name, cwd, age in (("proj-a", tmpa, 90 * 60), ("proj-b", tmpb, 40 * 60)):
                        proj = os.path.join(htmp, ".claude", "projects", proj_name)
                        os.makedirs(proj)
                        _transcript(
                            os.path.join(proj, "s1.jsonl"), cwd, time.time() - age
                        )
                    out = io.StringIO()
                    with _nag_env():
                        code = nag_scan.run_scan(htmp, out=out)
                    self.assertEqual(code, 0)
                    result = out.getvalue().splitlines()
                    self.assertEqual(len(result), 2)
                    self.assertIn("90m", result[0])
                    self.assertIn("40m", result[1])
                    self.assertIn("proj-a", result[0])
                    self.assertIn("open=7", result[0])
                    next_text = result[0].split("next=", 1)[1]
                    self.assertEqual(len(next_text), 80)


class T6CliTest(unittest.TestCase):
    def test_bl39_t6_cli_scan_and_bad_args(self):
        with temp_dir(prefix="pl-test-nag-scan-t6-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t6home-") as htmp:
                _write(
                    os.path.join(tmp, "BACKLOG.md"),
                    "- [ ] alpha | pl | P2 | lean\n- [ ] beta\n",
                )
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                _transcript(
                    os.path.join(proj, "s1.jsonl"), tmp, time.time() - 3600
                )
                with _nag_env():
                    code, out_text, _ = _scan(
                        ["nag", "scan", "--home", htmp, "--idle-minutes", "30"]
                    )
                self.assertEqual(code, 0)
                self.assertEqual(
                    out_text,
                    "IDLE proj-a 60m open=2 next=alpha | pl | P2 | lean\n",
                )
        with self.assertRaises(SystemExit) as raised:
            cli.main(["nag", "scan", "--idle-minutes", "-1"])
        self.assertEqual(raised.exception.code, 2)


class T7WindowsEnvTest(unittest.TestCase):
    def test_bl39_t7_notify_windows_text_only_in_env(self):
        with temp_dir(prefix="pl-test-nag-scan-t7-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t7home-") as htmp:
                item = "alpha | pl | P2 | lean"
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] %s\n" % item)
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                _transcript(
                    os.path.join(proj, "s1.jsonl"), tmp, time.time() - 3600
                )
                with mock.patch(
                    "packleader.nag_scan._platform", return_value="win32"
                ):
                    with mock.patch(
                        "packleader.nag_scan.subprocess.run", side_effect=_ok_run
                    ) as mocked:
                        with _nag_env():
                            code, out_text, _ = _scan(
                                ["nag", "scan", "--home", htmp, "--notify"]
                            )
                self.assertEqual(code, 0)
                self.assertIn("IDLE proj-a ", out_text)
                self.assertEqual(mocked.call_count, 1)
                argv = mocked.call_args[0][0]
                self.assertEqual(argv[:3], ["powershell", "-NoProfile", "-Command"])
                for element in argv:
                    self.assertNotIn(item, element)
                env = mocked.call_args[1]["env"]
                self.assertIn(item, env["PL_NAG_TEXT"])
                self.assertEqual(
                    env["PL_NAG_TITLE"],
                    "Packleader: idle session with open backlog",
                )


class T8ArgvTest(unittest.TestCase):
    def test_bl39_t8_notify_argv_darwin_and_linux(self):
        with mock.patch(
            "packleader.nag_scan._platform", return_value="darwin"
        ):
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=_ok_run
            ) as mocked:
                nag_scan.notify("T", "X")
        argv = mocked.call_args[0][0]
        self.assertEqual(argv[0], "osascript")
        self.assertEqual(argv[-2:], ["T", "X"])
        with mock.patch(
            "packleader.nag_scan._platform", return_value="linux"
        ):
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=_ok_run
            ) as mocked:
                nag_scan.notify("T", "X")
        self.assertEqual(mocked.call_args[0][0], ["notify-send", "T", "X"])
        with mock.patch(
            "packleader.nag_scan._platform", return_value="freebsd"
        ):
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=_ok_run
            ) as mocked:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    nag_scan.notify("T", "X")
        self.assertFalse(mocked.called)
        self.assertIn("notify unsupported", err.getvalue())


class T9DedupeTest(unittest.TestCase):
    def test_bl39_t9_dedupe_and_state(self):
        with temp_dir(prefix="pl-test-nag-scan-t9-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t9home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                path = os.path.join(proj, "s1.jsonl")
                _transcript(path, tmp, time.time() - 3600)
                state_path = os.path.join(htmp, ".packleader", "nag_scan.json")
                with _nag_env():
                    code, out_text, _ = _scan(["nag", "scan", "--home", htmp])
                self.assertEqual(code, 0)
                self.assertIn("IDLE proj-a ", out_text)
                self.assertFalse(os.path.exists(state_path))
                with mock.patch(
                    "packleader.nag_scan._platform", return_value="linux"
                ):
                    with mock.patch(
                        "packleader.nag_scan.subprocess.run", side_effect=_ok_run
                    ) as mocked:
                        with _nag_env():
                            code, out_text, _ = _scan(
                                ["nag", "scan", "--home", htmp, "--notify"]
                            )
                        self.assertEqual(code, 0)
                        self.assertIn("IDLE proj-a ", out_text)
                        self.assertEqual(mocked.call_count, 1)
                        with open(state_path, encoding="utf-8") as handle:
                            data = json.load(handle)
                        self.assertIn("proj-a/s1.jsonl", data["notified"])
                        code, out_text, _ = _scan(
                            ["nag", "scan", "--home", htmp, "--notify"]
                        )
                        self.assertEqual(code, 0)
                        self.assertIn("IDLE proj-a ", out_text)
                        self.assertEqual(mocked.call_count, 1)
                        os.utime(path, (time.time() - 3540, time.time() - 3540))
                        code, out_text, _ = _scan(
                            ["nag", "scan", "--home", htmp, "--notify"]
                        )
                        self.assertEqual(code, 0)
                        self.assertIn("IDLE proj-a ", out_text)
                        self.assertEqual(mocked.call_count, 2)


class T10FailureTest(unittest.TestCase):
    def test_bl39_t10_notify_failure_never_raises(self):
        with temp_dir(prefix="pl-test-nag-scan-t10-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t10home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                _transcript(
                    os.path.join(proj, "s1.jsonl"), tmp, time.time() - 3600
                )
                state_path = os.path.join(htmp, ".packleader", "nag_scan.json")
                with mock.patch(
                    "packleader.nag_scan._platform", return_value="linux"
                ):
                    with mock.patch(
                        "packleader.nag_scan.subprocess.run",
                        side_effect=OSError("no notifier"),
                    ):
                        with _nag_env():
                            code, out_text, err_text = _scan(
                                ["nag", "scan", "--home", htmp, "--notify"]
                            )
                self.assertEqual(code, 0)
                self.assertIn("IDLE proj-a ", out_text)
                self.assertIn("nag scan: notify failed: no notifier", err_text)
                with open(state_path, encoding="utf-8") as handle:
                    data = json.load(handle)
                self.assertIn("proj-a/s1.jsonl", data["notified"])
        with temp_dir(prefix="pl-test-nag-scan-t10b-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t10bhome-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                proj = os.path.join(htmp, ".claude", "projects", "proj-a")
                os.makedirs(proj)
                _transcript(
                    os.path.join(proj, "s1.jsonl"), tmp, time.time() - 3600
                )
                argv = ["notify-send", "t", "x"]

                def _rc1(*args, **kwargs):
                    seen = args[0] if args else argv
                    return subprocess.CompletedProcess(seen, 1, "", "boom")

                with mock.patch(
                    "packleader.nag_scan._platform", return_value="linux"
                ):
                    with mock.patch(
                        "packleader.nag_scan.subprocess.run", side_effect=_rc1
                    ):
                        with _nag_env():
                            code, out_text, err_text = _scan(
                                ["nag", "scan", "--home", htmp, "--notify"]
                            )
                self.assertEqual(code, 0)
                self.assertIn("IDLE proj-a ", out_text)
                self.assertIn("nag scan: notify failed:", err_text)


class T11WindowsScheduleTest(unittest.TestCase):
    def test_bl39_t11_schedule_windows(self):
        with mock.patch(
            "packleader.nag_scan._platform", return_value="win32"
        ):
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=_ok_run
            ) as mocked:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(["nag", "schedule", "install"])
                self.assertEqual(code, 0)
                argv = mocked.call_args[0][0]
                self.assertEqual(
                    argv[:8],
                    [
                        "schtasks",
                        "/Create",
                        "/SC",
                        "MINUTE",
                        "/MO",
                        "30",
                        "/TN",
                        "PackleaderNagScan",
                    ],
                )
                self.assertEqual(argv[8], "/TR")
                self.assertIn(str(Path(sys.executable).parent), argv[9])
                self.assertTrue(argv[9].endswith("-m packleader nag scan --notify"))
                self.assertEqual(argv[10], "/F")
                first = out.getvalue().splitlines()[0]
                self.assertTrue(first.startswith("$ schtasks /Create"))
        with mock.patch(
            "packleader.nag_scan._platform", return_value="win32"
        ):
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=_ok_run
            ) as mocked:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = cli.main(["nag", "schedule", "remove"])
                self.assertEqual(code, 0)
                self.assertEqual(
                    mocked.call_args[0][0],
                    ["schtasks", "/Delete", "/TN", "PackleaderNagScan", "/F"],
                )
        with mock.patch(
            "packleader.nag_scan._platform", return_value="win32"
        ):
            def _rc1(args, **kwargs):
                return subprocess.CompletedProcess(args, 1, "", "")

            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=_rc1
            ):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main(["nag", "schedule", "show"])
                self.assertEqual(code, 0)
                self.assertIn("not installed", out.getvalue())


class T12CronScheduleTest(unittest.TestCase):
    def test_bl39_t12_schedule_cron_rewrites_only_tagged_line(self):
        table = "MAILTO=x\n0 5 * * * other\n*/30 * * * * old  # packleader-nag-scan\n"
        with mock.patch(
            "packleader.nag_scan._platform", return_value="linux"
        ):
            calls = [
                subprocess.CompletedProcess(["crontab", "-l"], 0, table, ""),
                subprocess.CompletedProcess(["crontab", "-"], 0, "", ""),
            ]
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=calls
            ) as mocked:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = cli.main(["nag", "schedule", "install"])
                self.assertEqual(code, 0)
                written = mocked.call_args_list[1][1]["input"]
                self.assertEqual(written.count("0 5 * * * other"), 1)
                tagged = [
                    line
                    for line in written.splitlines()
                    if line.endswith("# packleader-nag-scan")
                ]
                self.assertEqual(len(tagged), 1)
                self.assertNotIn("old", written)
                self.assertNotIn("\r", written)
        with mock.patch(
            "packleader.nag_scan._platform", return_value="linux"
        ):
            calls = [
                subprocess.CompletedProcess(["crontab", "-l"], 0, table, ""),
                subprocess.CompletedProcess(["crontab", "-"], 0, "", ""),
            ]
            with mock.patch(
                "packleader.nag_scan.subprocess.run", side_effect=calls
            ) as mocked:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = cli.main(["nag", "schedule", "remove"])
                self.assertEqual(code, 0)
                written = mocked.call_args_list[1][1]["input"]
                self.assertNotIn("# packleader-nag-scan", written)
                self.assertIn("0 5 * * * other", written)
                self.assertNotIn("\r", written)


class T13BareHookTest(unittest.TestCase):
    def test_bl39_t13_bare_hook_form_unchanged(self):
        with temp_dir(prefix="pl-test-nag-scan-t13-") as tmp:
            with temp_dir(prefix="pl-test-nag-scan-t13home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                stdin_text = json.dumps({"session_id": "s1", "cwd": tmp})
                with mock.patch("pathlib.Path.home", return_value=Path(htmp)):
                    with _nag_env():
                        with mock.patch.object(sys, "stdin", io.StringIO(stdin_text)):
                            out = io.StringIO()
                            with contextlib.redirect_stdout(out):
                                code = cli.main(["nag"])
                self.assertEqual(code, 0)
                first = out.getvalue()
                with temp_dir(prefix="pl-test-nag-scan-t13home2-") as htmp2:
                    with _nag_env():
                        second_out = io.StringIO()
                        nag.run(io.StringIO(stdin_text), home=htmp2, out=second_out)
                second = second_out.getvalue()
                self.assertEqual(first, second)
                lines = first.strip().splitlines()
                self.assertEqual(len(lines), 1)
                payload = json.loads(lines[0])
                self.assertEqual(payload["decision"], "block")


if __name__ == "__main__":
    unittest.main()
