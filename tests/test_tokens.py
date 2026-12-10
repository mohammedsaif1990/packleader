"""BL-68 `pl tokens` tests (Do 3, tests T1-T7)."""

import contextlib
import io
import json
import os
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from packleader import cli
from packleader import tokens
from tests.support import temp_dir


TODAY = date(2026, 12, 10)


def _assistant(day, cwd=None, mid=None, request_id=None, uuid=None,
               usage=None, content=None):
    record = {
        "type": "assistant",
        "timestamp": "%sT10:00:00.000Z" % day,
    }
    if cwd is not None:
        record["cwd"] = cwd
    if request_id is not None:
        record["requestId"] = request_id
    if uuid is not None:
        record["uuid"] = uuid
    message: dict = {}
    if mid is not None:
        message["id"] = mid
    message["usage"] = dict(usage) if usage is not None else {}
    message["content"] = list(content) if content is not None else []
    record["message"] = message
    return record


def _write_lines(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            if isinstance(line, str):
                handle.write(line + "\n")
            else:
                handle.write(json.dumps(line) + "\n")


def _write_t1(base):
    path = Path(base) / "p1" / "s1.jsonl"
    usage_a = {
        "input_tokens": 2,
        "cache_creation_input_tokens": 1000,
        "cache_read_input_tokens": 9000,
        "output_tokens": 50,
    }
    usage_a2 = dict(usage_a, output_tokens=120)
    usage_b = {
        "input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 30000,
        "output_tokens": 10,
    }
    _write_lines(path, [
        _assistant("2026-12-10", cwd="C:\\x\\alpha", mid="m1",
                   usage=usage_a),
        _assistant("2026-12-10", cwd="C:\\x\\alpha", mid="m1",
                   usage=usage_a2),
        _assistant("2026-12-10", cwd="C:\\x\\alpha", mid="m2",
                   usage=usage_b),
        {"type": "user", "message": {"content": "hi"}},
        "not json {",
    ])
    return str(path)


class Bl68TokensTest(unittest.TestCase):
    def test_bl68_t1_dedupe_and_stats(self):
        with temp_dir() as base:
            _write_t1(base)
            data = tokens.collect(base, today=TODAY)
        self.assertEqual(data["since"], "2026-12-04")
        self.assertEqual(data["today"], "2026-12-10")
        self.assertEqual(len(data["rows"]), 1)
        row = data["rows"][0]
        self.assertEqual(row["date"], "2026-12-10")
        self.assertEqual(row["project"], "alpha")
        self.assertEqual(row["calls"], 2)
        self.assertEqual(row["avg_context"], 20001)
        self.assertEqual(row["peak_context"], 30000)
        self.assertEqual(row["output_tokens"], 130)
        self.assertEqual(row["sleep_calls"], 0)
        self.assertEqual(
            data["total"],
            {
                "calls": 2,
                "avg_context": 20001,
                "peak_context": 30000,
                "output_tokens": 130,
                "sleep_calls": 0,
            },
        )

    def test_bl68_t2_days_projects_and_window(self):
        with temp_dir() as base:
            _write_lines(Path(base) / "a.jsonl", [
                _assistant("2026-12-10", cwd="/w/alpha", mid="m-a",
                           usage={"input_tokens": 1}),
            ])
            _write_lines(Path(base) / "b.jsonl", [
                _assistant("2026-12-09", cwd="C:\\w\\beta", mid="m-b",
                           usage={"input_tokens": 1}),
            ])
            _write_lines(Path(base) / "c.jsonl", [
                _assistant("2026-12-01", cwd="/w/gamma", mid="m-c",
                           usage={"input_tokens": 1}),
            ])
            _write_lines(Path(base) / "pdir" / "d.jsonl", [
                _assistant("2026-12-10", mid="m-d",
                           usage={"input_tokens": 1}),
            ])
            data = tokens.collect(base, today=TODAY)
            self.assertEqual(
                [(row["date"], row["project"]) for row in data["rows"]],
                [
                    ("2026-12-09", "beta"),
                    ("2026-12-10", "alpha"),
                    ("2026-12-10", "pdir"),
                ],
            )
            data_day = tokens.collect(base, days=1, today=TODAY)
            self.assertEqual(
                [(row["date"], row["project"]) for row in data_day["rows"]],
                [("2026-12-10", "alpha"), ("2026-12-10", "pdir")],
            )
            data_proj = tokens.collect(base, project="ALP", today=TODAY)
            self.assertEqual(
                [(row["date"], row["project"])
                 for row in data_proj["rows"]],
                [("2026-12-10", "alpha")],
            )

    def test_bl68_t3_sleep_calls(self):
        def _sleep_block(block_id, name, command):
            return {
                "type": "tool_use",
                "id": block_id,
                "name": name,
                "input": {"command": command},
            }

        with temp_dir() as base:
            _write_lines(Path(base) / "s.jsonl", [
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m1",
                    content=[_sleep_block("t1", "Bash", "sleep 600")],
                ),
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m2",
                    content=[_sleep_block("t1", "Bash", "sleep 600")],
                ),
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m3",
                    content=[_sleep_block(
                        "t2", "PowerShell", "Start-Sleep -Seconds 90"
                    )],
                ),
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m4",
                    content=[_sleep_block("t3", "Bash", "sleep 59")],
                ),
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m5",
                    content=[_sleep_block("t4", "Read", "sleep 600")],
                ),
            ])
            data = tokens.collect(base, today=TODAY)
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["rows"][0]["sleep_calls"], 2)
        self.assertEqual(data["total"]["sleep_calls"], 2)

    def test_bl68_t4_render(self):
        with temp_dir() as base:
            _write_t1(base)
            data = tokens.collect(base, today=TODAY)
        text = tokens.render(data)
        lines = text.splitlines()
        expected_header = (
            f"{'date':<10}  {'project':<20}  {'calls':>6}  "
            f"{'avg ctx':>8}  {'peak ctx':>9}  {'output':>9}  "
            f"{'sleeps':>7}"
        )
        self.assertEqual(lines[0], expected_header)
        row_lines = [
            line for line in lines
            if line.startswith("2026-12-10  alpha")
        ]
        self.assertEqual(len(row_lines), 1)
        self.assertIn("20.0k", row_lines[0])
        self.assertIn("30.0k", row_lines[0])
        self.assertIn("0.1k", row_lines[0])
        total_lines = [
            line for line in lines if line.startswith("total")
        ]
        self.assertEqual(len(total_lines), 1)
        with temp_dir() as base:
            empty = tokens.collect(base, today=TODAY)
            empty_text = tokens.render(empty)
        self.assertIn(
            "no assistant calls from 2026-12-04 to 2026-12-10",
            empty_text,
        )
        self.assertTrue(
            empty_text.endswith("under " + str(base)),
            empty_text,
        )

    def test_bl68_t5_cli(self):
        with temp_dir() as base:
            _write_t1(base)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli.main([
                    "tokens", "--dir", base, "--json", "--days", "3650",
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["rows"][0]["calls"], 2)

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli.main(["tokens", "--dir", base, "--days", "0"])
            self.assertEqual(rc, 2)
            self.assertIn("--days must be >= 1", err.getvalue())

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli.main([
                    "tokens", "--dir",
                    os.path.join(base, "missing"),
                ])
            self.assertEqual(rc, 2)
            self.assertIn("no transcripts directory", err.getvalue())

    def test_bl68_t6_old_file_skipped(self):
        with temp_dir() as base:
            path = Path(base) / "old.jsonl"
            _write_lines(path, [
                _assistant("2026-12-10", cwd="/w/alpha", mid="m1",
                           usage={"input_tokens": 1}),
            ])
            old_ts = datetime(
                2026, 11, 1, tzinfo=timezone.utc
            ).timestamp()
            os.utime(path, (old_ts, old_ts))
            data = tokens.collect(base, today=TODAY)
        self.assertEqual(data["rows"], [])

    def test_bl68_t7_id_fallback(self):
        with temp_dir() as base:
            _write_lines(Path(base) / "f.jsonl", [
                _assistant("2026-12-10", cwd="/w/alpha", request_id="r1",
                           uuid="u-a", usage={"input_tokens": 1}),
                _assistant("2026-12-10", cwd="/w/alpha", request_id="r1",
                           uuid="u-b", usage={"input_tokens": 1}),
                _assistant("2026-12-10", cwd="/w/alpha", uuid="u1",
                           usage={"input_tokens": 1}),
                _assistant("2026-12-10", cwd="/w/alpha",
                           usage={"input_tokens": 1}),
            ])
            data = tokens.collect(base, today=TODAY)
        self.assertEqual(data["total"]["calls"], 2)
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["rows"][0]["calls"], 2)

    def test_bl70_t8_subfolder_cwd_keeps_session_label(self):
        with temp_dir() as base:
            _write_lines(Path(base) / "s.jsonl", [
                _assistant("2026-12-10", cwd="/w/alpha", mid="m1",
                           usage={"input_tokens": 1}),
                _assistant("2026-12-10", cwd="/w/alpha/audit/sub", mid="m2",
                           usage={"input_tokens": 1}),
            ])
            data = tokens.collect(base, today=TODAY)
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["rows"][0]["project"], "alpha")
        self.assertEqual(data["rows"][0]["calls"], 2)
        with temp_dir() as base:
            _write_lines(Path(base) / "s.jsonl", [
                _assistant("2026-12-10", cwd="/w/alpha", mid="m1",
                           usage={"input_tokens": 1}),
                _assistant("2026-12-10", cwd="/w/alpha/audit/sub", mid="m2",
                           usage={"input_tokens": 1}),
            ])
            data = tokens.collect(base, project="alpha", today=TODAY)
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["rows"][0]["calls"], 2)

    def test_bl70_t9_first_cwd_from_user_record(self):
        with temp_dir() as base:
            _write_lines(Path(base) / "s.jsonl", [
                {"type": "user", "cwd": "C:\\w\\beta",
                 "message": {"content": "hi"}},
                _assistant("2026-12-10", cwd="C:\\w\\beta\\x", mid="m1",
                           usage={"input_tokens": 1}),
            ])
            data = tokens.collect(base, today=TODAY)
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["rows"][0]["project"], "beta")


if __name__ == "__main__":
    unittest.main()
