"""Parallel nag tests for BL-93 (Do 5)."""

import hashlib
import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from packleader import nag, rules, status
from tests.support import temp_dir
from tests.test_nag_busy import _block_payload, _nag_env, _shell_launch, _write


PARALLEL_LINE = "- Parallel by default: whatever can run side by side should. When you start a job (Spark, a judge, gates, a build, a review), start the next independent task in the same reply: brief, judge or read the next item, write notes, work in another worktree. Run independent briefs, judges and gates side by side within the host's limits (one heavy build per host). Wait only when every open item depends on the running work or on the owner, and say so in one line."


class Bl93NagParallelTest(unittest.TestCase):
    def test_bl93_t1_rules_v9_parallel_line(self):
        self.assertEqual(rules.RULES_VERSION, 10)
        block = rules.render()
        self.assertTrue(block.startswith("<!-- packleader:rules begin v10 -->"))
        lines = block.split("\n")
        self.assertEqual(lines.count(PARALLEL_LINE), 1)
        self.assertEqual(
            len([line for line in lines if line.startswith("- Never sit idle")]),
            0,
        )

    def test_bl93_t2_moving_job_parallel_block(self):
        with temp_dir(prefix="pl-test-nag-parallel-t2-") as tmp:
            with temp_dir(prefix="pl-test-nag-parallel-t2home-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, "- [ ] alpha\n")
                os.makedirs(os.path.join(tmp, ".packleader", "jobs"))
                fake = {
                    "done": [],
                    "ongoing": [{"id": "j1", "stalled": False}],
                    "left": [],
                    "done_older": 0,
                    "show_left": False,
                }
                with mock.patch.dict(os.environ):
                    os.environ.pop("PACKLEADER_NO_PARALLEL_NAG", None)
                    with _nag_env():
                        with mock.patch(
                            "packleader.status.collect", return_value=fake
                        ):
                            with mock.patch(
                                "packleader.nag.offer.message", return_value=""
                            ):
                                out = io.StringIO()
                                code = nag.run(
                                    io.StringIO(
                                        json.dumps(
                                            {"session_id": "s1", "cwd": tmp}
                                        )
                                    ),
                                    home=htmp,
                                    out=out,
                                )
                self.assertEqual(code, 0)
                payload = _block_payload(out.getvalue())
                self.assertEqual(
                    payload["reason"].split("\n"),
                    [
                        "Packleader: a job or background task is running and the backlog has open items"
                        " (%s)." % backlog,
                        "Do not wait on it: start the next item that does not depend on the running work (other files, another worktree) now, in parallel:",
                        "- alpha",
                        "Make sure a watcher for the running work exists (run_in_background, pl wait or pl waitfor) so its notice wakes you.",
                        "If every open item depends on the running work or waits on the owner, say so in one line and stop.",
                    ],
                )

    def test_bl93_t3_pending_task_parallel_then_cap(self):
        with temp_dir(prefix="pl-test-nag-parallel-t3-") as tmp:
            with temp_dir(prefix="pl-test-nag-parallel-t3home-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, "- [ ] alpha\n")
                moment = datetime.now(timezone.utc) - timedelta(seconds=5)
                transcript = os.path.join(tmp, "transcript.jsonl")
                _write(transcript, json.dumps(_shell_launch("b1", moment)) + "\n")
                payload = json.dumps(
                    {
                        "session_id": "s1",
                        "cwd": tmp,
                        "transcript_path": transcript,
                    }
                )
                seen = []
                with mock.patch.dict(os.environ):
                    os.environ.pop("PACKLEADER_NO_PARALLEL_NAG", None)
                    with _nag_env():
                        for _ in range(3):
                            out = io.StringIO()
                            code = nag.run(
                                io.StringIO(payload), home=htmp, out=out
                            )
                            seen.append((code, out.getvalue()))
                for code, text in seen[:2]:
                    self.assertEqual(code, 0)
                    reason = _block_payload(text)["reason"]
                    self.assertTrue(
                        reason.startswith(
                            "Packleader: a job or background task is running"
                        )
                    )
                self.assertEqual(seen[2][0], 0)
                self.assertEqual(seen[2][1], "")
                left = status.read_left(backlog, by_priority=True)
                want = hashlib.sha256(
                    ("parallel\n" + "\n".join(left)).encode("utf-8")
                ).hexdigest()
                with open(
                    os.path.join(htmp, ".packleader", "nag", "s1.json"),
                    "r",
                    encoding="utf-8",
                    newline="\n",
                ) as handle:
                    state = json.loads(handle.read())
                self.assertEqual(state["key"], want)

    def test_bl93_t4_opt_out_and_idle_unchanged(self):
        with temp_dir(prefix="pl-test-nag-parallel-t4a-") as tmp:
            with temp_dir(prefix="pl-test-nag-parallel-t4ahome-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, "- [ ] alpha\n")
                os.makedirs(os.path.join(tmp, ".packleader", "jobs"))
                fake = {
                    "done": [],
                    "ongoing": [{"id": "j1", "stalled": False}],
                    "left": [],
                    "done_older": 0,
                    "show_left": False,
                }
                with _nag_env(PACKLEADER_NO_PARALLEL_NAG="1"):
                    with mock.patch(
                        "packleader.status.collect", return_value=fake
                    ):
                        out = io.StringIO()
                        code = nag.run(
                            io.StringIO(
                                json.dumps({"session_id": "s1", "cwd": tmp})
                            ),
                            home=htmp,
                            out=out,
                        )
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue(), "")
                self.assertFalse(
                    os.path.exists(
                        os.path.join(htmp, ".packleader", "nag", "s1.json")
                    )
                )
        with temp_dir(prefix="pl-test-nag-parallel-t4b-") as tmp:
            with temp_dir(prefix="pl-test-nag-parallel-t4bhome-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, "- [ ] alpha\n")
                with mock.patch.dict(os.environ):
                    os.environ.pop("PACKLEADER_NO_PARALLEL_NAG", None)
                    with _nag_env():
                        out = io.StringIO()
                        code = nag.run(
                            io.StringIO(
                                json.dumps({"session_id": "s1", "cwd": tmp})
                            ),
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
                left = status.read_left(backlog, by_priority=True)
                want = hashlib.sha256(
                    "\n".join(left).encode("utf-8")
                ).hexdigest()
                with open(
                    Path(htmp) / ".packleader" / "nag" / "s1.json",
                    "r",
                    encoding="utf-8",
                    newline="\n",
                ) as handle:
                    state = json.loads(handle.read())
                self.assertEqual(state["key"], want)

    def test_bl93_t5_only_stalled_keeps_stall_reason(self):
        with temp_dir(prefix="pl-test-nag-parallel-t5-") as tmp:
            with temp_dir(prefix="pl-test-nag-parallel-t5home-") as htmp:
                backlog = os.path.join(tmp, "BACKLOG.md")
                _write(backlog, "- [ ] alpha\n")
                os.makedirs(os.path.join(tmp, ".packleader", "jobs"))
                fake = {
                    "done": [],
                    "ongoing": [{"id": "j1", "stalled": True, "quiet_min": 15}],
                    "left": [],
                    "done_older": 0,
                    "show_left": False,
                }
                with mock.patch.dict(os.environ):
                    os.environ.pop("PACKLEADER_NO_PARALLEL_NAG", None)
                    with _nag_env():
                        with mock.patch(
                            "packleader.status.collect", return_value=fake
                        ):
                            out = io.StringIO()
                            code = nag.run(
                                io.StringIO(
                                    json.dumps({"session_id": "s1", "cwd": tmp})
                                ),
                                home=htmp,
                                out=out,
                            )
                self.assertEqual(code, 0)
                reason = _block_payload(out.getvalue())["reason"]
                self.assertTrue(
                    reason.startswith("Packleader: a job looks stalled")
                )
                self.assertFalse(
                    reason.startswith(
                        "Packleader: a job or background task is running"
                    )
                )


if __name__ == "__main__":
    unittest.main()
