"""BL-148e `pl health --trend` per-day counts (round 1)."""

import contextlib
import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from packleader import cli
from packleader import health
from tests.support import temp_dir


def _noon_ts(day):
    moment = datetime(day.year, day.month, day.day, 12, 0, 0, tzinfo=timezone.utc)
    return moment.timestamp()


def _assistant_record(cwd, day, uid, content):
    return {
        "type": "assistant",
        "cwd": cwd,
        "timestamp": "%sT10:00:00Z" % day,
        "uuid": "u-%s" % uid,
        "message": {"id": "m-%s" % uid, "content": content, "usage": {}},
    }


def _text_block(text):
    return {"type": "text", "text": text}


def _sleep_block(block_id, command):
    return {
        "type": "tool_use",
        "id": block_id,
        "name": "Bash",
        "input": {"command": command},
    }


def _write_session(home, name, cwd, day, records):
    path = Path(home) / ".claude" / "projects" / "p" / ("%s.jsonl" % name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")
    stamp = _noon_ts(day)
    os.utime(path, (stamp, stamp))
    return path


def _write_t1(home, tmp):
    d0 = datetime.now(timezone.utc).date()
    d1 = d0 - timedelta(days=1)
    d0s = d0.isoformat()
    d1s = d1.isoformat()
    cwd = str(tmp)
    _write_session(home, "a", cwd, d0, [
        _assistant_record(cwd, d0s, "a1", [_sleep_block("t-a1", "sleep 120")]),
        _assistant_record(
            cwd, d0s, "a2",
            [_text_block("**Done:** x\n**Ongoing:** y\n**Left:** z")],
        ),
    ])
    _write_session(home, "b", cwd, d0, [
        _assistant_record(cwd, d0s, "b1", [_text_block("all fine")]),
    ])
    _write_session(home, "c", cwd, d1, [
        _assistant_record(
            cwd, d1s, "c1",
            [_text_block("Shall I go on with the next step?")],
        ),
    ])
    return d0, d1


class Bl148eTrendTest(unittest.TestCase):
    def test_bl148e_t1_trend_counts(self):
        with temp_dir(prefix="pl-test-bl148e-t1-") as tmp:
            with temp_dir(prefix="pl-test-bl148e-t1-home-") as home:
                d0, d1 = _write_t1(home, tmp)
                d0s = d0.isoformat()
                d1s = d1.isoformat()
                d0m2s = (d0 - timedelta(days=2)).isoformat()
                data = health.collect(tmp, home=home, days=3, trend=True)
                self.assertEqual(
                    data["trend"],
                    [
                        {
                            "date": d0m2s,
                            "sessions": 0,
                            "no_footer": 0,
                            "asks_go": 0,
                            "sleeps": 0,
                        },
                        {
                            "date": d1s,
                            "sessions": 1,
                            "no_footer": 1,
                            "asks_go": 1,
                            "sleeps": 0,
                        },
                        {
                            "date": d0s,
                            "sessions": 2,
                            "no_footer": 1,
                            "asks_go": 0,
                            "sleeps": 1,
                        },
                    ],
                )

    def test_bl148e_t2_owner_item_not_asks_go(self):
        with temp_dir(prefix="pl-test-bl148e-t2-") as tmp:
            with temp_dir(prefix="pl-test-bl148e-t2-home-") as home:
                d0 = datetime.now(timezone.utc).date()
                d0s = d0.isoformat()
                cwd = str(tmp)
                _write_session(home, "q", cwd, d0, [
                    _assistant_record(
                        cwd, d0s, "q1",
                        [_text_block("Shall I push main now?")],
                    ),
                ])
                data = health.collect(tmp, home=home, days=3, trend=True)
                entry = [
                    item for item in data["trend"] if item["date"] == d0s
                ][0]
                self.assertEqual(entry["sessions"], 1)
                self.assertEqual(entry["no_footer"], 1)
                self.assertEqual(entry["asks_go"], 0)

    def test_bl148e_t3_render_trend(self):
        with temp_dir(prefix="pl-test-bl148e-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl148e-t3-home-") as home:
                d0, d1 = _write_t1(home, tmp)
                d0s = d0.isoformat()
                d1s = d1.isoformat()
                d0m2s = (d0 - timedelta(days=2)).isoformat()
                plain = health.collect(tmp, home=home, days=3)
                self.assertEqual(
                    set(plain.keys()), {"root", "findings", "ok"}
                )
                data = health.collect(tmp, home=home, days=3, trend=True)
                text = health.render(data)
                tail = text.splitlines()[-4:]
                self.assertEqual(
                    tail,
                    [
                        "Trend (last 3 days):",
                        "  %s  sessions 0, no footer 0, asks for a go 0, long sleeps 0" % d0m2s,
                        "  %s  sessions 1, no footer 1, asks for a go 1, long sleeps 0" % d1s,
                        "  %s  sessions 2, no footer 1, asks for a go 0, long sleeps 1" % d0s,
                    ],
                )
        self.assertEqual(
            health.render({
                "findings": [],
                "ok": ["x"],
                "trend": [{
                    "date": "2026-01-01",
                    "sessions": 1,
                    "no_footer": 0,
                    "asks_go": 0,
                    "sleeps": 0,
                }],
            }),
            "pl health: 0 finding(s), 1 ok\n"
            "Everything checked is in order.\n"
            "Trend (last 1 days):\n"
            "  2026-01-01  sessions 1, no footer 0, asks for a go 0, long sleeps 0",
        )

    def test_bl148e_t4_cli_trend(self):
        with temp_dir(prefix="pl-test-bl148e-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl148e-t4-home-") as home:
                _write_t1(home, tmp)
                today = datetime.now(timezone.utc).date().isoformat()
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main([
                        "health",
                        "--root", tmp,
                        "--home", home,
                        "--trend",
                        "--json",
                    ])
                self.assertIn(code, (0, 1))
                payload = json.loads(out.getvalue())
                self.assertEqual(len(payload["trend"]), 7)
                self.assertEqual(payload["trend"][-1]["date"], today)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = cli.main([
                        "health",
                        "--root", tmp,
                        "--home", home,
                        "--trend",
                    ])
                self.assertIn(code, (0, 1))
                self.assertIn("Trend (last 7 days):", out.getvalue())

    def test_bl148e_t5_missing_dir_and_manual(self):
        with temp_dir(prefix="pl-test-bl148e-t5-") as tmp:
            with temp_dir(prefix="pl-test-bl148e-t5-home-") as home:
                missing = os.path.join(tmp, "missing")
                data = health.collect(
                    tmp, home=home, transcripts=missing, days=2, trend=True
                )
                today = datetime.now(timezone.utc).date()
                self.assertEqual(
                    [item["date"] for item in data["trend"]],
                    [
                        (today - timedelta(days=1)).isoformat(),
                        today.isoformat(),
                    ],
                )
                for entry in data["trend"]:
                    self.assertEqual(
                        entry,
                        {
                            "date": entry["date"],
                            "sessions": 0,
                            "no_footer": 0,
                            "asks_go": 0,
                            "sleeps": 0,
                        },
                    )
        root = Path(__file__).resolve().parent.parent
        manual = (root / "docs" / "manual.md").read_text(encoding="utf-8")
        self.assertIn(
            "`pl health --trend` adds one line per day of the window",
            manual,
        )


if __name__ == "__main__":
    unittest.main()
