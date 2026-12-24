"""BL-189: pending tasks are counted from the end of the transcript."""

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from packleader import nag
from tests.support import temp_dir
from tests.test_nag_busy import _completion_str, _shell_launch

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _plain(hours):
    moment = NOW - timedelta(hours=hours)
    return {
        "type": "assistant",
        "timestamp": moment.isoformat().replace("+00:00", "Z"),
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "hello"}],
        },
    }


class PendingFromTheEndTest(unittest.TestCase):
    def count(self, records):
        with temp_dir(prefix="pl-test-bl189-") as tmp:
            path = os.path.join(tmp, "transcript.jsonl")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                for record in records:
                    handle.write(json.dumps(record) + "\n")
            real = nag._lines_back
            seen = [0]

            def wrap(p):
                for line in real(p):
                    seen[0] += 1
                    yield line

            with mock.patch.object(nag, "_lines_back", wrap):
                return (nag._pending_tasks(path, NOW.timestamp()), seen[0])

    def test_bl189_t1_old_part_is_not_read(self):
        records = [_plain(30)] * 3000
        records = records + [_shell_launch("new", NOW - timedelta(hours=1))]
        records = records + [_plain(0.5)] * 5
        found, lines = self.count(records)
        self.assertEqual(found, 1)
        self.assertGreater(lines, 5)
        self.assertLess(lines, 200)

    def test_bl189_t2_a_short_old_run_does_not_stop(self):
        for depth in (1, 99):
            with self.subTest(depth=depth):
                records = [_shell_launch("t", NOW - timedelta(hours=5))]
                records = records + [_plain(20)] * depth
                records = records + [_plain(1)]
                found, _ = self.count(records)
                self.assertEqual(found, 1)

    def test_bl189_t3_ends_and_old_starts(self):
        start = _shell_launch("b1", NOW - timedelta(hours=2))
        done = _completion_str("b1", NOW - timedelta(hours=1))
        found, _ = self.count([start, done])
        self.assertEqual(found, 0)
        found, _ = self.count([start])
        self.assertEqual(found, 1)
        found, _ = self.count([_shell_launch("old", NOW - timedelta(hours=7))])
        self.assertEqual(found, 0)

    def test_bl189_t4_records_without_a_usable_time(self):
        records = [_shell_launch("b1", NOW - timedelta(hours=1))]
        for _ in range(60):
            records.append({"type": "summary"})
            records.append({"type": "user", "timestamp": 5})
            records.append({"type": "user", "timestamp": "x"})
        found, _ = self.count(records)
        self.assertEqual(found, 1)

    def test_bl189_t5_a_line_with_a_broken_byte(self):
        with temp_dir(prefix="pl-test-bl189-t5-") as tmp:
            path = os.path.join(tmp, "transcript.jsonl")
            raw = json.dumps(
                _shell_launch("b1", NOW - timedelta(hours=1))
            ).encode("utf-8")
            raw = raw.replace(b"launch shell", b"launch \xff shell")
            with open(path, "wb") as handle:
                handle.write(raw + b"\n")
            self.assertEqual(nag._pending_tasks(path, NOW.timestamp()), 1)


if __name__ == "__main__":
    unittest.main()
