"""BL-65 busy-transcript and priority backlog tests."""

import contextlib
import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from packleader import nag, status
from tests.support import temp_dir


T_BACKLOG = "- [ ] alpha | pl | P2 | lean\n"


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


@contextlib.contextmanager
def _nag_env(**overrides):
    with mock.patch.dict(os.environ):
        os.environ.pop("PACKLEADER_BACKLOG", None)
        os.environ.pop("PACKLEADER_NO_NAG", None)
        os.environ.pop("PACKLEADER_NO_HOOK", None)
        for key, value in overrides.items():
            os.environ[key] = value
        yield


def _block_payload(out_text):
    lines = out_text.strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["decision"] == "block"
    return payload


def _iso_moment(moment):
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _shell_launch(task_id, moment):
    return {
        "type": "user",
        "timestamp": _iso_moment(moment),
        "toolUseResult": {
            "stdout": "",
            "stderr": "",
            "interrupted": False,
            "backgroundTaskId": task_id,
            "backgroundOutputPath": "out.log",
        },
        "message": {"role": "user", "content": "launch shell"},
    }


def _agent_launch(task_id, moment):
    return {
        "type": "user",
        "timestamp": _iso_moment(moment),
        "toolUseResult": {
            "isAsync": True,
            "status": "async_launched",
            "agentId": task_id,
            "description": "agent work",
        },
        "message": {"role": "user", "content": "launch agent"},
    }


def _completion_str(task_id, moment, state="completed"):
    return {
        "type": "user",
        "timestamp": _iso_moment(moment),
        "origin": {"kind": "task-notification"},
        "message": {
            "role": "user",
            "content": (
                "<task-notification>\n<task-id>%s</task-id>\n"
                "<status>%s</status>\n</task-notification>" % (task_id, state)
            ),
        },
    }


def _completion_list(task_id, moment, state="stopped"):
    return {
        "type": "user",
        "timestamp": _iso_moment(moment),
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        "prompt <task-notification><task-id>%s</task-id>"
                        "<status>%s</status></task-notification>" % (task_id, state)
                    ),
                }
            ],
        },
    }


class Bl65NagBusyTest(unittest.TestCase):
    def test_bl65_t1_pending_shell_parallel_block(self):
        with temp_dir(prefix="pl-test-nag-busy-t1-") as tmp:
            with temp_dir(prefix="pl-test-nag-busy-t1home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T_BACKLOG)
                moment = datetime.now(timezone.utc) - timedelta(seconds=5)
                transcript = os.path.join(tmp, "transcript.jsonl")
                _write(transcript, json.dumps(_shell_launch("b1", moment)) + "\n")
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
                        "Packleader: a job or background task is running"
                    )
                )
                self.assertTrue(
                    os.path.exists(
                        os.path.join(htmp, ".packleader", "nag", "s1.json")
                    )
                )

    def test_bl65_t2_finished_shell_blocks(self):
        with temp_dir(prefix="pl-test-nag-busy-t2-") as tmp:
            with temp_dir(prefix="pl-test-nag-busy-t2home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T_BACKLOG)
                moment = datetime.now(timezone.utc) - timedelta(seconds=5)
                done = moment + timedelta(seconds=1)
                transcript = os.path.join(tmp, "transcript.jsonl")
                _write(
                    transcript,
                    json.dumps(_shell_launch("b1", moment)) + "\n"
                    + json.dumps(_completion_str("b1", done)) + "\n",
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

    def test_bl65_t3_agent_and_prompt_notice(self):
        with temp_dir(prefix="pl-test-nag-busy-t3-") as tmp:
            with temp_dir(prefix="pl-test-nag-busy-t3home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), T_BACKLOG)
                moment = datetime.now(timezone.utc) - timedelta(seconds=5)
                transcript = os.path.join(tmp, "transcript.jsonl")
                _write(transcript, json.dumps(_agent_launch("a1", moment)) + "\n")
                first = io.StringIO(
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
                    code = nag.run(first, home=htmp, out=out)
                self.assertEqual(code, 0)
                payload = _block_payload(out.getvalue())
                self.assertTrue(
                    payload["reason"].startswith(
                        "Packleader: a job or background task is running"
                    )
                )
                later = moment + timedelta(seconds=2)
                with open(transcript, "a", encoding="utf-8", newline="") as handle:
                    handle.write(json.dumps(_completion_list("a1", later)) + "\n")
                second = io.StringIO(
                    json.dumps(
                        {
                            "session_id": "s1",
                            "cwd": tmp,
                            "transcript_path": transcript,
                        }
                    )
                )
                out2 = io.StringIO()
                with _nag_env():
                    code2 = nag.run(second, home=htmp, out=out2)
                self.assertEqual(code2, 0)
                _block_payload(out2.getvalue())

    def test_bl65_t4_stale_and_direct(self):
        fixed = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)
        now_ts = fixed.timestamp()
        with temp_dir(prefix="pl-test-nag-busy-t4-") as tmp:
            stale = os.path.join(tmp, "stale.jsonl")
            _write(
                stale,
                json.dumps(
                    _shell_launch("old1", fixed - timedelta(hours=7))
                ) + "\n",
            )
            self.assertEqual(nag._pending_tasks(stale, now=now_ts), 0)
            fresh = os.path.join(tmp, "fresh.jsonl")
            _write(
                fresh,
                json.dumps(
                    _shell_launch("new1", fixed - timedelta(hours=1))
                ) + "\n",
            )
            self.assertEqual(nag._pending_tasks(fresh, now=now_ts), 1)
            no_stamp = os.path.join(tmp, "no_stamp.jsonl")
            _write(
                no_stamp,
                json.dumps(
                    {
                        "type": "user",
                        "toolUseResult": {"backgroundTaskId": "b9"},
                    }
                ) + "\n",
            )
            self.assertEqual(nag._pending_tasks(no_stamp, now=now_ts), 0)
            self.assertEqual(
                nag._pending_tasks(os.path.join(tmp, "missing.jsonl"), now=now_ts),
                0,
            )
            garbage = os.path.join(tmp, "garbage.jsonl")
            _write(
                garbage,
                "not json\n[1, 2, 3]\n[\"backgroundTaskId\"]\n{oops\n",
            )
            self.assertEqual(nag._pending_tasks(garbage, now=now_ts), 0)
            assistant = os.path.join(tmp, "assistant.jsonl")
            _write(
                assistant,
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": _iso_moment(fixed),
                        "toolUseResult": {"backgroundTaskId": "bx"},
                    }
                ) + "\n",
            )
            self.assertEqual(nag._pending_tasks(assistant, now=now_ts), 0)

    def test_bl65_t5_priority_order(self):
        lines = [
            "- [ ] c | pl | P3 | lean",
            "- [ ] a | pl | P1 | lean",
            "- [ ] n none",
            "- [ ] z | pl | P0 | lean",
            "- [ ] b | pl | P2 | lean",
            "- [ ] y | pl | P1 | lean",
            "- [ ] q | pl | P4 | lean",
        ]
        with temp_dir(prefix="pl-test-nag-busy-t5-") as tmp:
            with temp_dir(prefix="pl-test-nag-busy-t5home-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, "\n".join(lines) + "\n")
                self.assertEqual(
                    status.read_left(backlog, by_priority=True),
                    [
                        "z | pl | P0 | lean",
                        "a | pl | P1 | lean",
                        "y | pl | P1 | lean",
                        "b | pl | P2 | lean",
                        "c | pl | P3 | lean",
                    ],
                )
                self.assertEqual(
                    status.read_left(backlog),
                    [
                        "c | pl | P3 | lean",
                        "a | pl | P1 | lean",
                        "n none",
                        "z | pl | P0 | lean",
                        "b | pl | P2 | lean",
                    ],
                )
                stream = io.StringIO(json.dumps({"session_id": "s1", "cwd": tmp}))
                out = io.StringIO()
                with _nag_env():
                    code = nag.run(stream, home=htmp, out=out)
                self.assertEqual(code, 0)
                reason = _block_payload(out.getvalue())["reason"]
                self.assertLess(
                    reason.index("- z | pl | P0 | lean"),
                    reason.index("- a | pl | P1 | lean"),
                )

    def test_bl65_t6_no_transcript_field(self):
        cases = ["missing_field", "missing_file"]
        for name in cases:
            with self.subTest(name):
                with temp_dir(prefix="pl-test-nag-busy-t6-") as tmp:
                    with temp_dir(prefix="pl-test-nag-busy-t6home-") as htmp:
                        _write(os.path.join(tmp, "BACKLOG.md"), T_BACKLOG)
                        if name == "missing_field":
                            payload = {"session_id": "s1", "cwd": tmp}
                        else:
                            payload = {
                                "session_id": "s1",
                                "cwd": tmp,
                                "transcript_path": os.path.join(tmp, "nope.jsonl"),
                            }
                        out = io.StringIO()
                        with _nag_env():
                            code = nag.run(
                                io.StringIO(json.dumps(payload)),
                                home=htmp,
                                out=out,
                            )
                        self.assertEqual(code, 0)
                        reason = _block_payload(out.getvalue())["reason"]
                        self.assertTrue(
                            reason.startswith(
                                "Packleader: no job or background task is running"
                            )
                        )


if __name__ == "__main__":
    unittest.main()
