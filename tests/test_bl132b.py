"""BL-132b `pl health` sleep call listing and finding groups (round 1)."""

import unittest
from datetime import datetime, timezone
from pathlib import Path

from packleader import health, tokens
from tests.support import temp_dir
from tests.test_health import _write_transcript
from tests.test_tokens import TODAY, _assistant, _write_lines


def _sleep_block(block_id, name, command):
    return {
        "type": "tool_use",
        "id": block_id,
        "name": name,
        "input": {"command": command},
    }


def _seven_blocks():
    return [
        _sleep_block("t%d" % n, "Bash", "sleep %d" % (119 + n))
        for n in range(1, 8)
    ]


class Bl132bTokensSleepsTest(unittest.TestCase):
    def test_bl132b_t1_sleeps_list(self):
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
        sleeps = data["sleeps"]
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(
            sleeps[0],
            {
                "date": "2026-12-10",
                "project": "alpha",
                "seconds": 600.0,
                "command": "sleep 600",
            },
        )
        self.assertEqual(sleeps[1]["seconds"], 90.0)
        self.assertEqual(sleeps[1]["command"], "Start-Sleep -Seconds 90")

    def test_bl132b_t2_command_first_line_and_cut(self):
        long_command = "sleep 300 && " + "x" * 200
        with temp_dir() as base:
            _write_lines(Path(base) / "s.jsonl", [
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m1",
                    content=[_sleep_block(
                        "t1", "Bash", "sleep 300\necho done"
                    )],
                ),
                _assistant(
                    "2026-12-10", cwd="/w/alpha", mid="m2",
                    content=[_sleep_block("t2", "Bash", long_command)],
                ),
            ])
            data = tokens.collect(base, today=TODAY)
        sleeps = data["sleeps"]
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(sleeps[0]["command"], "sleep 300")
        self.assertEqual(len(sleeps[1]["command"]), 80)


class Bl132bHealthCallsTest(unittest.TestCase):
    def test_bl132b_t3_calls_and_render_lines(self):
        with temp_dir(prefix="pl-test-bl132b-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl132b-t3-home-") as home:
                _write_transcript(
                    home, tmp, "**Done:** x", extra_blocks=_seven_blocks()
                )
                data = health.collect(tmp, home=home, days=7)
                found = [
                    item for item in data["findings"]
                    if item["id"] == "sessions-sleep"
                ]
                self.assertEqual(len(found), 1)
                self.assertEqual(len(found[0]["calls"]), 7)
                text = health.render(data)
        today = datetime.now(timezone.utc).date().isoformat()
        self.assertEqual(text.count("  call: "), 5)
        self.assertIn(
            "  call: %s sleep 120s: sleep 120" % today, text
        )
        self.assertIn(
            "  ... and 2 more (pl health --json lists all)", text
        )

    def test_bl132b_t4_config_before_sessions(self):
        with temp_dir(prefix="pl-test-bl132b-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl132b-t4-home-") as home:
                _write_transcript(
                    home, tmp, "**Done:** x", extra_blocks=_seven_blocks()
                )
                data = health.collect(tmp, home=home, days=7)
                rules_found = [
                    item for item in data["findings"]
                    if item["id"] == "rules-project"
                ]
                sleep_found = [
                    item for item in data["findings"]
                    if item["id"] == "sessions-sleep"
                ]
                self.assertEqual(len(rules_found), 1)
                self.assertEqual(len(sleep_found), 1)
                text = health.render(data)
        config_at = text.index("Config:")
        sessions_at = text.index("Sessions:")
        rules_at = text.index(rules_found[0]["what"])
        sleep_at = text.index(sleep_found[0]["what"])
        self.assertLess(config_at, rules_at)
        self.assertLess(rules_at, sessions_at)
        self.assertLess(sessions_at, sleep_at)

    def test_bl132b_t5_empty_unchanged(self):
        self.assertEqual(
            health.render({"findings": [], "ok": ["x"]}),
            "pl health: 0 finding(s), 1 ok\n"
            "Everything checked is in order.",
        )


if __name__ == "__main__":
    unittest.main()
