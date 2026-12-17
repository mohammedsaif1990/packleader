"""BL-133a: `pl status` lists the older rounds of a member."""

import contextlib
import io
import json
import os
import unittest

from packleader import cli
from packleader import status
from packleader.pipeline import state
from tests.support import temp_dir
from tests.test_implement import _new_batch


def _two_round_setup(root):
    batch = _new_batch(root, "01-x")
    data = state.load(batch)
    state.add_round(
        data, "app", brief="b", brief_sha1="s",
        worktree=batch, branch="b", base_sha="h",
    )
    state.add_round(
        data, "app", brief="b", brief_sha1="s",
        worktree=batch, branch="b", base_sha="h",
    )
    state.set_step(
        data, "app", 1, "implement", job="j-1", outcome="FAILED",
    )
    state.set_step(
        data, "app", 2, "put",
        dest=".packleader/run/brief_app_r2.md",
    )
    state.save(batch, data)
    return batch


def _one_round_setup(root):
    batch = _new_batch(root, "01-x")
    data = state.load(batch)
    state.add_round(
        data, "app", brief="b", brief_sha1="s",
        worktree=batch, branch="b", base_sha="h",
    )
    state.set_step(
        data, "app", 1, "implement", job="j-1", outcome="FAILED",
    )
    state.save(batch, data)
    return batch


class Bl133aTest(unittest.TestCase):
    def test_t1_collect_rounds_and_older_rounds(self):
        with temp_dir(prefix="pl-test-bl133-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _two_round_setup(root)
            found = status.collect(root, peek=True)
            self.assertEqual(
                found["rounds"],
                [
                    {
                        "batch": "01-x",
                        "member": "app",
                        "round": 2,
                        "step": "put",
                        "outcome": None,
                    }
                ],
            )
            self.assertEqual(
                found["older_rounds"],
                [
                    {
                        "batch": "01-x",
                        "member": "app",
                        "round": 1,
                        "step": "implement",
                        "outcome": "FAILED",
                    }
                ],
            )

    def test_t2_render_older_rounds_block(self):
        with temp_dir(prefix="pl-test-bl133-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _two_round_setup(root)
            found = status.collect(root, peek=True)
            text = status.render(found)
            self.assertIn("Older rounds:", text)
            self.assertIn("  01-x app r1 implement FAILED", text)
            self.assertIn("  01-x app r2 put", text)
            self.assertGreater(
                text.index("Older rounds:"), text.index("Rounds:"),
            )

    def test_t3_single_round_has_no_older(self):
        with temp_dir(prefix="pl-test-bl133-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _one_round_setup(root)
            found = status.collect(root, peek=True)
            self.assertEqual(found["older_rounds"], [])
            self.assertNotIn("Older rounds:", status.render(found))

    def test_t4_json_older_rounds_key(self):
        with temp_dir(prefix="pl-test-bl133-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _two_round_setup(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(
                    ["status", "--json", "--peek", "--root", root]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(len(payload["older_rounds"]), 1)
            self.assertEqual(payload["older_rounds"][0]["round"], 1)
        with temp_dir(prefix="pl-test-bl133-") as tmp:
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            _one_round_setup(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(
                    ["status", "--json", "--peek", "--root", root]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertNotIn("older_rounds", payload)


if __name__ == "__main__":
    unittest.main()
