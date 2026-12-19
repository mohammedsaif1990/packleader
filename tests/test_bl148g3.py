"""Stop hook machine-block check tests for BL-148g3."""

import io
import json
import os
import unittest

from packleader import blocks, nag
from tests.support import temp_dir
from tests.test_bl115 import _env
from tests.test_nag import _block_payload, _write


def _stop(tmp, htmp, message=None, **extra):
    data = {"session_id": "s1", "cwd": tmp}
    if message is not None:
        data["last_assistant_message"] = message
    data.update(extra)
    out = io.StringIO()
    code = nag.run(io.StringIO(json.dumps(data)), home=htmp, out=out)
    assert code == 0
    return out.getvalue()


class T1HandoffTest(unittest.TestCase):
    def test_bl148g3_t1_handoff(self):
        self.assertEqual(
            blocks.handoff("x\n\n**Done:** a\n**Ongoing:** b\n**Left:** memory is low, tell me when it is back"),
            ("memory", "**Left:** memory is low, tell me when it is back"),
        )
        self.assertEqual(
            blocks.handoff("**Left:**\n- the remote server is down, let me know when the connection is back"),
            ("network", "- the remote server is down, let me know when the connection is back"),
        )
        self.assertEqual(blocks.handoff("**Left:** check the connection")[0], "network")
        self.assertEqual(blocks.handoff("**Left:** the disk is full, ping me when there is space")[0], "disk")
        self.assertEqual(blocks.handoff("**Left:** tell me when you are back"), ("", ""))
        self.assertEqual(blocks.handoff("**Left:** push main needs your go"), ("", ""))
        self.assertEqual(blocks.handoff("memory is low, tell me when\n**Left:** nothing"), ("", ""))
        self.assertEqual(blocks.handoff(None), ("", ""))
        self.assertEqual(blocks.handoff("no footer here"), ("", ""))
        self.assertEqual(
            blocks.handoff("**Left:** let me know when you approve the server deploy", owner=nag._owner_line),
            ("", ""),
        )
        self.assertEqual(
            blocks.handoff("**Left:** let me know when you approve the server deploy")[0],
            "network",
        )
        self.assertEqual(
            blocks.SENTENCES["memory"],
            "your memory is low, I'll continue once we have enough memory",
        )
        self.assertEqual(
            blocks.SENTENCES["network"],
            "the remote server is unreachable right now, I'll continue once we have the connection back",
        )


class T2BlockReasonTest(unittest.TestCase):
    def test_bl148g3_t2_block_reason(self):
        message = "Work is paused.\n\n**Done:** a\n**Ongoing:** none\n**Left:** your memory is low, let me know when I can go on"
        with temp_dir(prefix="pl-test-bl148g3-t2-") as tmp:
            with temp_dir(prefix="pl-test-bl148g3-t2home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                with _env(PACKLEADER_NO_FOOTER=""):
                    os.environ.pop("PACKLEADER_NO_BLOCK_CHECK", None)
                    out = _stop(tmp, htmp, message)
                reason = _block_payload(out)["reason"]
                self.assertTrue(
                    reason.startswith(
                        'Packleader: your Left: line hands a memory block to the owner: "**Left:** your memory is low, let me know when I can go on"'
                    )
                )
                self.assertIn(blocks.SENTENCES["memory"], reason)
                self.assertIn("pl waitfor --probe memory:2048 --timeout 60", reason)


class T3BlockOffTest(unittest.TestCase):
    def test_bl148g3_t3_block_off(self):
        message = "Work is paused.\n\n**Done:** a\n**Ongoing:** none\n**Left:** your memory is low, let me know when I can go on"
        prefix = "Packleader: your Left: line hands"
        with temp_dir(prefix="pl-test-bl148g3-t3-") as tmp:
            with temp_dir(prefix="pl-test-bl148g3-t3home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                with _env(PACKLEADER_NO_FOOTER="", PACKLEADER_NO_BLOCK_CHECK="1"):
                    out = _stop(tmp, htmp, message)
                if out != "":
                    self.assertFalse(_block_payload(out)["reason"].startswith(prefix))
                with _env(PACKLEADER_NO_FOOTER=""):
                    os.environ.pop("PACKLEADER_NO_BLOCK_CHECK", None)
                    self.assertEqual(_stop(tmp, htmp, message, stop_hook_active=True), "")
                with _env(PACKLEADER_NO_FOOTER=""):
                    os.environ.pop("PACKLEADER_NO_BLOCK_CHECK", None)
                    out = _stop(tmp, htmp, "All done.\n\n**Done:** x\n**Ongoing:** none\n**Left:** nothing")
                if out != "":
                    self.assertFalse(_block_payload(out)["reason"].startswith(prefix))


class T4LongLineTest(unittest.TestCase):
    def test_bl148g3_t4_long_line(self):
        left = "**Left:** network down, tell me when " + "x" * 262
        message = "Work is paused.\n\n**Done:** a\n**Ongoing:** none\n" + left
        with temp_dir(prefix="pl-test-bl148g3-t4-") as tmp:
            with temp_dir(prefix="pl-test-bl148g3-t4home-") as htmp:
                _write(os.path.join(tmp, "BACKLOG.md"), "- [ ] alpha\n")
                with _env(PACKLEADER_NO_FOOTER=""):
                    os.environ.pop("PACKLEADER_NO_BLOCK_CHECK", None)
                    out = _stop(tmp, htmp, message)
                reason = _block_payload(out)["reason"]
                first = reason.splitlines()[0]
                self.assertTrue(first.endswith('..."'))
                self.assertIn(left.strip()[:200], first)


class T5ManualTest(unittest.TestCase):
    def test_bl148g3_t5_manual(self):
        with open("docs/manual.md", encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text.count("PACKLEADER_NO_BLOCK_CHECK=1"), 2)
        self.assertIn("is sent back with the fixed sentence for the kind and the probe to start", text)


if __name__ == "__main__":
    unittest.main()
