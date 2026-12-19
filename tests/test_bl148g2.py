"""`pl drive blocked` marks a batch blocked by the machine until a probe passes (BL-148g2)."""

import contextlib
import io
import json
import os
import re
import unittest
from pathlib import Path

from packleader import cli
from packleader import drive
from packleader import health
from packleader.pipeline import state
from tests.support import temp_dir


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _run_catch(argv):
    out = io.StringIO()
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
    except SystemExit as exc:
        code = exc.code
    return code, out.getvalue(), err.getvalue()


def _batch(tmp, name, members, steps):
    batch = os.path.join(tmp, name)
    os.mkdir(batch)
    data = state.load(batch)
    for member in members:
        state.add_round(
            data,
            member,
            brief="brief_%s_r1.md" % member,
            brief_sha1="s1",
            worktree="w1",
            branch="br1",
            base_sha="h1",
        )
        for step_name, fields in steps.items():
            state.set_step(data, member, 1, step_name, **fields)
    state.save(batch, data)
    return batch


def _lines(out):
    return out.splitlines()


class T1BlockedWritesMarkerTest(unittest.TestCase):
    def test_t1_blocked_disk_writes_marker_and_watch_line(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1", "--path", tmp]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                out,
                "drive: blocked %s (disk)\n"
                "say: the disk is full, I'll continue once there is enough free space\n"
                "fix: none on the allow-list\n"
                "watch: pl waitfor --probe disk:1:%s --timeout 60\n" % (b1, tmp),
            )
            with open(os.path.join(b1, "drive.blocked"), encoding="ascii") as handle:
                marker = json.load(handle)
            self.assertEqual(marker["kind"], "disk")
            self.assertEqual(marker["probe"], "disk:1:%s" % tmp)
            self.assertEqual(marker["timeout"], 60)
            self.assertTrue(
                re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", marker["since"])
            )
            records = drive.read_log(b1)
            self.assertEqual(records[-1]["kind"], "blocked")
            self.assertEqual(records[-1]["block"], "disk")

    def test_t1_blocked_memory_network_and_space_watch_lines(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(["drive", "blocked", b1, "--kind", "memory"])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out)[3],
                "watch: pl waitfor --probe memory:2048 --timeout 60",
            )
            code, out, err = _run(
                [
                    "drive", "blocked", b1, "--kind", "network",
                    "--host", "example.org", "--port", "443", "--timeout", "5",
                ]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out)[3],
                "watch: pl waitfor --probe network:example.org:443 --timeout 5",
            )
            spaced = os.path.join(tmp, "has space")
            os.mkdir(spaced)
            code, out, err = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1", "--path", spaced]
            )
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(
                _lines(out)[3],
                'watch: pl waitfor --probe "disk:1:%s" --timeout 60' % spaced,
            )


class T2BlockedNextTest(unittest.TestCase):
    def test_t2_blocked_next_names_blocked_step(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, _, _ = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1000000000000",
                 "--path", tmp]
            )
            self.assertEqual(code, 0)
            code, out, err = _run(["drive", "next", b1])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(lines[0], "next: blocked")
            self.assertEqual(
                lines[1],
                "command: pl waitfor --probe disk:1000000000000:%s --timeout 60" % tmp,
            )
            self.assertTrue(
                lines[2].startswith(
                    "why: the disk is full, I'll continue once there is enough"
                    " free space; last check: "
                )
            )
            self.assertIn("need 1000000000000", lines[2])
            self.assertTrue(os.path.exists(os.path.join(b1, "drive.blocked")))
            code, out, err = _run(["drive", "next", b1, "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertEqual(payload["action"], "blocked")
            self.assertIsNone(payload["member"])
            self.assertIsNone(payload["round"])


class T3ResumedNextTest(unittest.TestCase):
    def test_t3_passing_probe_resumes_and_names_real_step(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            b2 = _batch(tmp, "b2", ["app"], {})
            code, _, _ = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1", "--path", tmp]
            )
            self.assertEqual(code, 0)
            code, out1, err = _run(["drive", "next", b1])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines1 = _lines(out1)
            self.assertTrue(
                re.match(r"^resumed: disk \(\d+ MB free at .+, need 1\)$", lines1[0])
            )
            code, out2, err = _run(["drive", "next", b2])
            self.assertEqual(code, 0)
            self.assertEqual(
                [line.replace(b1, b2) for line in lines1[1:]], _lines(out2)
            )
            self.assertFalse(os.path.exists(os.path.join(b1, "drive.blocked")))
            records = drive.read_log(b1)
            self.assertEqual(records[-1]["kind"], "unblocked")
            self.assertEqual(records[-1]["block"], "disk")
            code, out3, err = _run(["drive", "next", b1])
            self.assertEqual(code, 0)
            self.assertEqual(
                [line.replace(b1, b2) for line in _lines(out3)], _lines(out2)
            )
            code, _, _ = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1", "--path", tmp]
            )
            self.assertEqual(code, 0)
            code, out4, err = _run(["drive", "next", b1, "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(out4)
            self.assertIn("resumed", payload)
            self.assertEqual(list(payload.keys())[-1], "resumed")


class T4StopWinsTest(unittest.TestCase):
    def test_t4_stop_wins_over_block(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, _, _ = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1000000000000",
                 "--path", tmp]
            )
            self.assertEqual(code, 0)
            code, _, _ = _run(["drive", "stop", b1])
            self.assertEqual(code, 0)
            code, out, err = _run(["drive", "next", b1])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertEqual(_lines(out)[0], "next: stopped")
            self.assertTrue(os.path.exists(os.path.join(b1, "drive.blocked")))
            kinds = [record.get("kind") for record in drive.read_log(b1)]
            self.assertNotIn("unblocked", kinds)


class T5ManyBatchesTest(unittest.TestCase):
    def test_t5_block_is_one_background_step_per_batch(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app", "web"], {})
            b2 = _batch(
                tmp, "b2", ["app"],
                {"implement": {"outcome": "RUNNING", "job": "j7"}},
            )
            code, _, _ = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1000000000000",
                 "--path", tmp]
            )
            self.assertEqual(code, 0)
            code, out, err = _run(["drive", "next", b1, b2])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(lines[0], "batch: %s" % b1)
            self.assertEqual(lines[1], "member: -")
            self.assertEqual(lines[2], "next: blocked")
            self.assertEqual(
                lines[3],
                "command: pl waitfor --probe disk:1000000000000:%s --timeout 60" % tmp,
            )
            self.assertTrue(lines[4].startswith("why: the disk is full, "))
            self.assertEqual(lines[5], "mode: background")
            self.assertEqual(sum(1 for line in lines if line.startswith("batch: ")), 2)
            code, out_json, err = _run(["drive", "next", b1, b2, "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(out_json)
            self.assertEqual(len(payload["steps"]), 2)
            first = payload["steps"][0]
            self.assertEqual(first["action"], "blocked")
            self.assertEqual(first["mode"], "background")
            self.assertIsNone(first["member"])
            self.assertEqual(
                set(first.keys()),
                {"action", "batch", "command", "member", "mode", "round", "why"},
            )
            second_background = 1 if payload["steps"][1]["mode"] == "background" else 0
            self.assertEqual(payload["background"], 1 + second_background)
            self.assertTrue(lines[-1].startswith("start now: "))
            self.assertIn(str(payload["background"]), lines[-1])


class T6BlockedErrorsTest(unittest.TestCase):
    def test_t6_network_without_port_writes_nothing(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(
                ["drive", "blocked", b1, "--kind", "network", "--host", "h"]
            )
            self.assertEqual(code, 2)
            self.assertIn("needs --host and --port", err)
            self.assertFalse(os.path.exists(os.path.join(b1, "drive.blocked")))

    def test_t6_bad_port_is_refused(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(
                ["drive", "blocked", b1, "--kind", "network",
                 "--host", "h", "--port", "70000"]
            )
            self.assertEqual(code, 2)
            self.assertIn("PORT must be 1-65535", err)

    def test_t6_bad_mb_is_refused(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "0",
                 "--path", tmp]
            )
            self.assertEqual(code, 2)

    def test_t6_bad_timeout_is_refused(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(
                ["drive", "blocked", b1, "--kind", "disk", "--mb", "1",
                 "--path", tmp, "--timeout", "0"]
            )
            self.assertEqual(code, 2)
            self.assertIn("--timeout must be > 0", err)

    def test_t6_missing_folder_is_refused(self):
        with temp_dir() as tmp:
            missing = os.path.join(tmp, "missing")
            code, out, err = _run(
                ["drive", "blocked", missing, "--kind", "disk", "--mb", "1",
                 "--path", tmp]
            )
            self.assertEqual(code, 2)
            self.assertIn("no such folder", err)

    def test_t6_bad_kind_exits_2(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run_catch(
                ["drive", "blocked", b1, "--kind", "cpu"]
            )
            self.assertEqual(code, 2)

    def test_t6_bad_marker_is_an_error(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            with open(os.path.join(b1, "drive.blocked"), mode="w",
                      encoding="ascii", newline="\n") as handle:
                handle.write("{")
            code, out, err = _run(["drive", "next", b1])
            self.assertEqual(code, 2)
            lines = _lines(out)
            self.assertEqual(lines[0], "next: error")
            self.assertIn("bad block marker", out)


class T7DocsTest(unittest.TestCase):
    def test_t7_health_and_manual_name_blocked(self):
        self.assertIn("pl drive blocked BATCH_DIR --kind memory", health.DRIVE_COMMAND_TEXT)
        self.assertIn("never hand the block to the owner", health.DRIVE_COMMAND_TEXT)
        health.DRIVE_COMMAND_TEXT.encode("ascii")
        top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        text = Path(os.path.join(top, "docs", "manual.md")).read_text(encoding="utf-8")
        self.assertIn("pl drive blocked BATCH --kind memory", text)
        self.assertIn("`log`, `blocked` |", text)
        self.assertEqual(
            drive.mode_of({"action": "blocked", "command": "x"}), "background"
        )


if __name__ == "__main__":
    unittest.main()
