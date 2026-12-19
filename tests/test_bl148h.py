"""`pl drive next` over several batches and members (BL-148h)."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path

from packleader import cli
from packleader.pipeline import state
from tests.support import temp_dir


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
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


class T1TwoFoldersTest(unittest.TestCase):
    def test_t1_two_folders_name_each_step(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            b2 = _batch(
                tmp, "b2", ["web"],
                {"implement": {"outcome": "RUNNING", "job": "j7"}},
            )
            code, out, err = _run(["drive", "next", b1, b2])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 15)
            self.assertEqual(lines[0], "batch: %s" % b1)
            self.assertEqual(lines[1], "member: app")
            self.assertEqual(lines[2], "next: implement")
            self.assertEqual(
                lines[3],
                "command: pl implement %s --member app --round 1" % b1,
            )
            self.assertTrue(lines[4].startswith("why: "))
            self.assertIn("has no implement", lines[4])
            self.assertEqual(lines[5], "mode: background")
            self.assertEqual(lines[6], "")
            self.assertEqual(lines[7], "batch: %s" % b2)
            self.assertEqual(lines[8], "member: web")
            self.assertEqual(lines[9], "next: wait")
            self.assertEqual(lines[10], "command: pl wait j7")
            self.assertIn("still RUNNING", lines[11])
            self.assertEqual(lines[12], "mode: background")
            self.assertEqual(lines[13], "")
            self.assertEqual(
                lines[14],
                "start now: 2 in the background, 0 in this session",
            )


class T2OneFolderTwoMembersTest(unittest.TestCase):
    def test_t2_two_members_name_both(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, "b1", ["app", "web"], {})
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 15)
            self.assertEqual(lines[1], "member: app")
            self.assertEqual(lines[2], "next: implement")
            self.assertEqual(lines[5], "mode: background")
            self.assertEqual(lines[8], "member: web")
            self.assertEqual(lines[9], "next: implement")
            self.assertEqual(lines[12], "mode: background")
            self.assertEqual(
                lines[14],
                "start now: 2 in the background, 0 in this session",
            )


class T3SessionAndNoneModesTest(unittest.TestCase):
    def test_t3_review_is_session_done_is_none(self):
        with temp_dir() as tmp:
            batch = os.path.join(tmp, "b1")
            os.mkdir(batch)
            data = state.load(batch)
            state.add_round(
                data, "app", brief="brief_app_r1.md", brief_sha1="s1",
                worktree="w1", branch="br1", base_sha="h1",
            )
            state.set_step(data, "app", 1, "commit", sha="abc")
            state.add_round(
                data, "web", brief="brief_web_r1.md", brief_sha1="s1",
                worktree="w1", branch="br1", base_sha="h1",
            )
            state.set_step(data, "web", 1, "commit", sha="abc")
            state.set_step(data, "web", 1, "review")
            state.set_step(data, "web", 1, "triage")
            state.save(batch, data)
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 15)
            self.assertEqual(lines[1], "member: app")
            self.assertEqual(lines[2], "next: review")
            self.assertEqual(lines[3], "command: -")
            self.assertEqual(lines[5], "mode: session")
            self.assertEqual(lines[8], "member: web")
            self.assertEqual(lines[9], "next: done")
            self.assertEqual(lines[12], "mode: none")
            self.assertEqual(
                lines[14],
                "start now: 0 in the background, 1 in this session",
            )


class T4JsonTest(unittest.TestCase):
    def test_t4_json_shape(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            b2 = _batch(
                tmp, "b2", ["web"],
                {"implement": {"outcome": "RUNNING", "job": "j7"}},
            )
            code, out, err = _run(["drive", "next", b1, b2, "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            data = json.loads(out)
            self.assertEqual(sorted(data.keys()), ["background", "session", "steps"])
            self.assertEqual(data["background"], 2)
            self.assertEqual(data["session"], 0)
            self.assertEqual(len(data["steps"]), 2)
            for step in data["steps"]:
                self.assertEqual(
                    sorted(step.keys()),
                    ["action", "batch", "command", "member", "mode", "round", "why"],
                )
            by_member = {s["member"]: s for s in data["steps"]}
            self.assertEqual(by_member["app"]["action"], "implement")
            self.assertEqual(by_member["app"]["mode"], "background")
            self.assertEqual(by_member["web"]["action"], "wait")
            self.assertEqual(by_member["web"]["command"], "pl wait j7")


class T5BadFolderTest(unittest.TestCase):
    def test_t5_bad_folder_is_error_block(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            bad = os.path.join(tmp, "bad")
            os.mkdir(bad)
            Path(os.path.join(bad, "state.json")).write_text(
                "{", encoding="utf-8", newline="\n"
            )
            code, out, err = _run(["drive", "next", b1, bad])
            self.assertEqual(code, 2)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertIn("batch: %s" % b1, lines)
            self.assertIn("batch: %s" % bad, lines)
            idx = lines.index("batch: %s" % bad)
            block = lines[idx:idx + 6]
            self.assertEqual(block[1], "member: -")
            self.assertEqual(block[2], "next: error")
            self.assertEqual(block[3], "command: -")
            self.assertIn("bad state file", block[4])
            self.assertEqual(block[5], "mode: error")

    def test_t5_member_needs_one_batch_folder(self):
        with temp_dir() as tmp:
            b1 = _batch(tmp, "b1", ["app"], {})
            bad = os.path.join(tmp, "bad")
            os.mkdir(bad)
            Path(os.path.join(bad, "state.json")).write_text(
                "{", encoding="utf-8", newline="\n"
            )
            code, out, err = _run(["drive", "next", b1, bad, "--member", "app"])
            self.assertEqual(code, 2)
            self.assertEqual(out, "")
            self.assertIn(
                "--member and --round need one batch folder", err
            )


class T6OldOutputAndStoppedTest(unittest.TestCase):
    def test_t6_one_folder_one_member_keeps_old_output(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, "b1", ["app"], {})
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0], "next: implement")
            self.assertEqual(
                lines[1],
                "command: pl implement %s --member app --round 1" % batch,
            )
            self.assertTrue(lines[2].startswith("why: "))
            self.assertNotIn("batch:", out)
            self.assertNotIn("mode:", out)

    def test_t6_stopped_batch_with_two_members(self):
        with temp_dir() as tmp:
            batch = _batch(tmp, "b1", ["app", "web"], {})
            Path(os.path.join(batch, "drive.stop")).write_text(
                "2026-01-01T00:00:00Z\n", encoding="ascii", newline="\n"
            )
            code, out, err = _run(["drive", "next", batch])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            lines = _lines(out)
            self.assertEqual(len(lines), 15)
            for member in ("app", "web"):
                idx = lines.index("member: %s" % member)
                self.assertEqual(lines[idx + 1], "next: stopped")
                self.assertEqual(lines[idx + 4], "mode: none")

    def test_t6_manual_paragraph(self):
        text = Path("docs/manual.md").read_text(encoding="utf-8")
        self.assertIn(
            "pl drive next audit/01-add-discount audit/02-fix-login", text
        )
        self.assertIn(
            "start now: N in the background, M in this session", text
        )


if __name__ == "__main__":
    unittest.main()
