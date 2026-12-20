"""BL-153: mid-turn completion notices clear pending tasks."""

import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone

from packleader import nag
from tests.support import temp_dir
from tests.test_nag_busy import (
    T_BACKLOG,
    _agent_launch,
    _block_payload,
    _iso_moment,
    _nag_env,
    _shell_launch,
    _write,
)


def _moment():
    return datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)


class Bl153NagNoticesTest(unittest.TestCase):
    def test_bl153_t1_queued_command_clears(self):
        cases = ["str", "list"]
        for name in cases:
            with self.subTest(name):
                with temp_dir(prefix="pl-test-bl153-t1-") as tmp:
                    moment = _moment()
                    now_ts = (moment + timedelta(minutes=1)).timestamp()
                    done = moment + timedelta(seconds=30)
                    if name == "str":
                        prompt = (
                            "<task-notification>\n<task-id>b1</task-id>\n"
                            "<status>completed</status>\n</task-notification>"
                        )
                    else:
                        prompt = [
                            {
                                "type": "text",
                                "text": (
                                    "<task-notification>"
                                    "<task-id>b1</task-id>"
                                    "</task-notification>"
                                ),
                            }
                        ]
                    notice = {
                        "type": "attachment",
                        "timestamp": _iso_moment(done),
                        "attachment": {
                            "type": "queued_command",
                            "prompt": prompt,
                            "commandMode": "task-notification",
                        },
                    }
                    path = os.path.join(tmp, "transcript.jsonl")
                    _write(
                        path,
                        json.dumps(_shell_launch("b1", moment)) + "\n"
                        + json.dumps(notice) + "\n",
                    )
                    self.assertEqual(
                        nag._pending_tasks(path, now=now_ts), 0
                    )

    def test_bl153_t2_enqueue_clears(self):
        with temp_dir(prefix="pl-test-bl153-t2-") as tmp:
            moment = _moment()
            now_ts = (moment + timedelta(minutes=1)).timestamp()
            done = moment + timedelta(seconds=30)
            notice = {
                "type": "queue-operation",
                "operation": "enqueue",
                "timestamp": _iso_moment(done),
                "sessionId": "s1",
                "content": (
                    "<task-notification>\n<task-id>a1</task-id>\n"
                    "</task-notification>"
                ),
            }
            path = os.path.join(tmp, "transcript.jsonl")
            _write(
                path,
                json.dumps(_agent_launch("a1", moment)) + "\n"
                + json.dumps(notice) + "\n",
            )
            self.assertEqual(nag._pending_tasks(path, now=now_ts), 0)

    def test_bl153_t3_narrow_guards(self):
        moment = _moment()
        now_ts = (moment + timedelta(minutes=1)).timestamp()
        done = moment + timedelta(seconds=30)
        stamp = _iso_moment(done)
        content = (
            "<task-notification>\n<task-id>b1</task-id>\n"
            "</task-notification>"
        )
        guards = [
            (
                "remove",
                {
                    "type": "queue-operation",
                    "operation": "remove",
                    "timestamp": stamp,
                    "sessionId": "s1",
                    "content": content,
                },
            ),
            (
                "task_status",
                {
                    "type": "attachment",
                    "timestamp": stamp,
                    "attachment": {
                        "type": "task_status",
                        "taskId": "b1",
                        "status": "completed",
                    },
                },
            ),
            (
                "number_prompt",
                {
                    "type": "attachment",
                    "timestamp": stamp,
                    "attachment": {
                        "type": "queued_command",
                        "prompt": 7,
                        "commandMode": "task-notification",
                    },
                },
            ),
            (
                "missing_prompt",
                {
                    "type": "attachment",
                    "timestamp": stamp,
                    "attachment": {
                        "type": "queued_command",
                        "commandMode": "task-notification",
                    },
                },
            ),
        ]
        for name, notice in guards:
            with self.subTest(name):
                with temp_dir(prefix="pl-test-bl153-t3-") as tmp:
                    path = os.path.join(tmp, "transcript.jsonl")
                    _write(
                        path,
                        json.dumps(_shell_launch("b1", moment)) + "\n"
                        + json.dumps(notice) + "\n",
                    )
                    self.assertEqual(
                        nag._pending_tasks(path, now=now_ts), 1
                    )
        with self.subTest("attachment_launch"):
            with temp_dir(prefix="pl-test-bl153-t3-") as tmp:
                path = os.path.join(tmp, "transcript.jsonl")
                only = {
                    "type": "attachment",
                    "timestamp": stamp,
                    "toolUseResult": {"backgroundTaskId": "b9"},
                    "attachment": {
                        "type": "queued_command",
                        "prompt": "x",
                    },
                }
                _write(path, json.dumps(only) + "\n")
                self.assertEqual(nag._pending_tasks(path, now=now_ts), 0)

    def test_bl153_t4_nag_run_quiet(self):
        with temp_dir(prefix="pl-test-bl153-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl153-t4home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T_BACKLOG)
                moment = datetime.now(timezone.utc) - timedelta(seconds=5)
                done = moment + timedelta(seconds=1)
                transcript = os.path.join(tmp, "transcript.jsonl")
                notice = {
                    "type": "attachment",
                    "timestamp": _iso_moment(done),
                    "attachment": {
                        "type": "queued_command",
                        "prompt": (
                            "<task-notification>\n<task-id>b1</task-id>\n"
                            "<status>completed</status>\n"
                            "</task-notification>"
                        ),
                        "commandMode": "task-notification",
                    },
                }
                _write(
                    transcript,
                    json.dumps(_shell_launch("b1", moment)) + "\n"
                    + json.dumps(notice) + "\n",
                )
                stream = io.StringIO(
                    json.dumps(
                        {
                            "session_id": "s1",
                            "cwd": tmp,
                            "transcript_path": transcript,
                        }
                    )
                )
                out = io.StringIO()
                with _nag_env():
                    code = nag.run(stream, home=htmp, out=out)
                self.assertEqual(code, 0)
                payload = _block_payload(out.getvalue())
                self.assertTrue(
                    payload["reason"].startswith(
                        "Packleader: no job or background task is running"
                    )
                )


if __name__ == "__main__":
    unittest.main()
