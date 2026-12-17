"""BL-143: footer check counts only interactive sessions and their last finished reply."""

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from packleader import health
from tests.support import temp_dir

FOOTER = "**Done:** a\n**Ongoing:** b\n**Left:** c"


def _user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def _result():
    return {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
            ],
        },
    }


def _text(text):
    return {
        "type": "assistant",
        "message": {
            "id": "m",
            "content": [{"type": "text", "text": text}],
            "usage": {},
        },
    }


def _tool():
    return {
        "type": "assistant",
        "message": {
            "id": "m",
            "content": [
                {
                    "type": "tool_use",
                    "id": "t1",
                    "name": "Bash",
                    "input": {"command": "ls"},
                }
            ],
            "usage": {},
        },
    }


def _write(home, root, rel, records):
    today = datetime.now(timezone.utc).date().isoformat()
    stamp = today + "T10:00:00Z"
    path = Path(home) / ".claude" / "projects" / "p" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            rec = dict(record)
            if "cwd" not in rec:
                rec["cwd"] = str(root)
            if "timestamp" not in rec:
                rec["timestamp"] = stamp
            handle.write(json.dumps(rec) + "\n")
    return path


def _footer_findings(data):
    return [
        item for item in data["findings"] if item["id"] == "sessions-footer"
    ]


class Bl143Test(unittest.TestCase):
    def test_bl143_t1_headless(self):
        with temp_dir(prefix="pl-test-b143-t1-") as tmp:
            with temp_dir(prefix="pl-test-b143-t1-home-") as home:
                first = _user("judge this")
                first["entrypoint"] = "sdk-cli"
                second = _text('{"score": 9}')
                second["entrypoint"] = "sdk-cli"
                _write(home, tmp, "s.jsonl", [first, second])
                data = health.collect(tmp, home=home, days=7)
                self.assertIn("sessions-footer", data["ok"])

    def test_bl143_t2_subagent(self):
        with temp_dir(prefix="pl-test-b143-t2-") as tmp:
            with temp_dir(prefix="pl-test-b143-t2-home-") as home:
                _write(home, tmp, "s.jsonl", [_user("hi"), _text(FOOTER)])
                _write(
                    home,
                    tmp,
                    "s/subagents/agent-a1.jsonl",
                    [_text("sub result")],
                )
                data = health.collect(tmp, home=home, days=7)
                self.assertIn("sessions-footer", data["ok"])

    def test_bl143_t3_sidechain(self):
        with temp_dir(prefix="pl-test-b143-t3-") as tmp:
            with temp_dir(prefix="pl-test-b143-t3-home-") as home:
                side = _text("side note")
                side["isSidechain"] = True
                _write(
                    home, tmp, "s.jsonl", [_user("hi"), _text(FOOTER), side]
                )
                data = health.collect(tmp, home=home, days=7)
                self.assertIn("sessions-footer", data["ok"])

    def test_bl143_t4_progress_line(self):
        with temp_dir(prefix="pl-test-b143-t4-") as tmp:
            with temp_dir(prefix="pl-test-b143-t4-home-") as home:
                _write(
                    home,
                    tmp,
                    "s.jsonl",
                    [
                        _user("hi"),
                        _text(FOOTER),
                        _user("next"),
                        _text("Meanwhile I check the log."),
                        _tool(),
                        _result(),
                    ],
                )
                data = health.collect(tmp, home=home, days=7)
                self.assertIn("sessions-footer", data["ok"])

    def test_bl143_t5_unfinished_first_turn(self):
        with temp_dir(prefix="pl-test-b143-t5-") as tmp:
            with temp_dir(prefix="pl-test-b143-t5-home-") as home:
                _write(
                    home,
                    tmp,
                    "s.jsonl",
                    [
                        _user("hi"),
                        _text(FOOTER),
                        _user("next"),
                        _tool(),
                        _result(),
                        _text("all fine"),
                    ],
                )
                data = health.collect(tmp, home=home, days=7)
                found = _footer_findings(data)
                self.assertEqual(len(found), 1)
                self.assertIn("1 of 1", found[0]["what"])
                self.assertIn("last finished reply", found[0]["what"])

    def test_bl143_t6_meta(self):
        with temp_dir(prefix="pl-test-b143-t6-") as tmp:
            with temp_dir(prefix="pl-test-b143-t6-home-") as home:
                meta = {
                    "type": "user",
                    "isMeta": True,
                    "message": {"role": "user", "content": "reminder"},
                }
                _write(
                    home,
                    tmp,
                    "s.jsonl",
                    [
                        _user("hi"),
                        _text(FOOTER),
                        _user("next"),
                        _text("all fine"),
                        meta,
                        _tool(),
                    ],
                )
                data = health.collect(tmp, home=home, days=7)
                self.assertIn("sessions-footer", data["ok"])


if __name__ == "__main__":
    unittest.main()
