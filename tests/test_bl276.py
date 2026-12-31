"""BL-276: a sleep in the background is a watcher and no polling."""

import io
import json
import os
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from packleader import guard_sleep, tokens
from tests.support import temp_dir


def _refused(**tool_input):
    out = io.StringIO()
    with mock.patch.dict(os.environ):
        os.environ.pop("PACKLEADER_NO_GUARD", None)
        guard_sleep.run(io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": tool_input})), out)
    return '"deny"' in out.getvalue()


class BackgroundSleepTest(unittest.TestCase):
    def test_bl276_t1_the_guard_lets_a_background_call_through(self):
        self.assertFalse(_refused(command="sleep 900; cat done.txt", run_in_background=True))

    def test_bl276_t2_the_guard_still_refuses_a_call_the_session_waits_for(self):
        self.assertTrue(_refused(command="sleep 900; cat done.txt"))
        self.assertTrue(_refused(command="sleep 900; cat done.txt", run_in_background=False))
        self.assertFalse(_refused(command="sleep 59", run_in_background=False))

    def test_bl276_t3_only_the_sleep_the_session_waits_for_is_counted(self):
        blocks = [
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "sleep 900", "run_in_background": True}},
            {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "sleep 600"}},
        ]
        line = {
            "type": "assistant", "timestamp": "2026-12-31T10:00:00.000Z",
            "message": {"id": "m1", "usage": {"input_tokens": 1, "output_tokens": 1}, "content": blocks},
        }
        with temp_dir(prefix="pl-test-bl276-") as tmp:
            folder = Path(tmp) / "C--work-app"
            folder.mkdir()
            (folder / "s.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
            data = tokens.collect(Path(tmp), days=7, today=date(2026, 12, 31))
        self.assertEqual(data["total"]["sleep_calls"], 1)
        self.assertEqual([entry["seconds"] for entry in data["sleeps"]], [600.0])


if __name__ == "__main__":
    unittest.main()
