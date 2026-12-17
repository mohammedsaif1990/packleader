"""`pl left` lists every open batch and round (BL-132d)."""

import contextlib
import io
import json
import unittest
from pathlib import Path

from packleader import cli
from packleader import left
from tests.support import temp_dir


def _run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _write_plan(tmp, batch, text):
    batch_dir = Path(tmp) / "audit" / batch
    batch_dir.mkdir(parents=True, exist_ok=True)
    (batch_dir / "plan.md").write_text(text, encoding="utf-8", newline="\n")


def _write_state(tmp, batch, members):
    batch_dir = Path(tmp) / "audit" / batch
    batch_dir.mkdir(parents=True, exist_ok=True)
    payload = {"schema": 1, "batch": batch, "members": members}
    (batch_dir / "state.json").write_text(
        json.dumps(payload), encoding="utf-8", newline="\n"
    )


def _make_t1_tree(tmp):
    _write_plan(tmp, "01-a", "# Plan 01-a\n")
    _write_state(
        tmp,
        "02-b",
        {
            "app": {
                "rounds": [
                    {
                        "n": 1,
                        "steps": {
                            "put": {"at": "2026-12-17T09:00:00Z"},
                            "commit": {"at": "2026-12-17T10:00:00Z"},
                        },
                    }
                ]
            }
        },
    )
    _write_state(
        tmp,
        "03-c",
        {
            "app": {
                "rounds": [
                    {
                        "n": 2,
                        "steps": {
                            "put": {"at": "2026-12-17T09:00:00Z"},
                            "verify": {
                                "at": "2026-12-17T10:00:00Z",
                                "outcome": "fail",
                            },
                        },
                    }
                ]
            }
        },
    )
    old_dir = Path(tmp) / "audit" / "04-old"
    old_dir.mkdir(parents=True, exist_ok=True)
    (old_dir / "notes.md").write_text("old notes\n", encoding="utf-8", newline="\n")


class PlLeftTest(unittest.TestCase):
    def test_t1_text_lists_open(self):
        with temp_dir(prefix="pl-test-bl132d-") as tmp:
            _make_t1_tree(tmp)
            code, out, err = _run_cli(["left", "--root", tmp])
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertIn("01-a: planned, no round yet", lines)
            self.assertIn(
                "03-c app: round 2 not committed, last step verify (outcome fail)",
                lines,
            )
            self.assertNotIn("02-b", out)
            self.assertNotIn("04-old", out)
            self.assertEqual(lines[-1], "left: 2 open in 2 batches")

    def test_t2_closed_and_committed_none_left(self):
        with temp_dir(prefix="pl-test-bl132d-") as tmp:
            _write_state(
                tmp,
                "02-b",
                {
                    "app": {
                        "rounds": [
                            {
                                "n": 1,
                                "steps": {
                                    "put": {"at": "2026-12-17T09:00:00Z"},
                                    "commit": {"at": "2026-12-17T10:00:00Z"},
                                },
                            }
                        ]
                    }
                },
            )
            _write_plan(tmp, "05-d", "Closed: dropped\n")
            lines = []
            code = left.run(tmp, out=lines.append)
            self.assertEqual(code, 0)
            self.assertEqual(lines, ["left: none"])

    def test_t3_no_audit_folder(self):
        with temp_dir(prefix="pl-test-bl132d-") as tmp:
            code, out, err = _run_cli(["left", "--root", tmp])
            self.assertEqual(code, 2)
            self.assertIn("pl left: no audit folder at", err)

    def test_t4_bad_state_file(self):
        with temp_dir(prefix="pl-test-bl132d-") as tmp:
            batch_dir = Path(tmp) / "audit" / "06-e"
            batch_dir.mkdir(parents=True, exist_ok=True)
            (batch_dir / "state.json").write_text(
                "not json", encoding="utf-8", newline="\n"
            )
            entries = left.collect(tmp)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["batch"], "06-e")
            self.assertTrue(entries[0]["reason"].startswith("bad state file"))

    def test_t5_json_counts_and_order(self):
        with temp_dir(prefix="pl-test-bl132d-") as tmp:
            _make_t1_tree(tmp)
            code, out, err = _run_cli(["left", "--root", tmp, "--json"])
            self.assertEqual(code, 1)
            data = json.loads(out)
            self.assertEqual(data["count"], 2)
            self.assertEqual(
                [entry["batch"] for entry in data["open"]], ["01-a", "03-c"]
            )

    def test_t6_two_members_one_committed(self):
        with temp_dir(prefix="pl-test-bl132d-") as tmp:
            _write_state(
                tmp,
                "07-f",
                {
                    "api": {
                        "rounds": [
                            {
                                "n": 1,
                                "steps": {
                                    "put": {"at": "2026-12-17T09:00:00Z"},
                                    "commit": {"at": "2026-12-17T10:00:00Z"},
                                },
                            }
                        ]
                    },
                    "app": {
                        "rounds": [
                            {
                                "n": 1,
                                "steps": {"put": {"at": "2026-12-17T09:00:00Z"}},
                            }
                        ]
                    },
                },
            )
            entries = left.collect(tmp)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["member"], "app")


if __name__ == "__main__":
    unittest.main()
