"""B5a-2 `packleader.pipeline.state` tests (T1-T7)."""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from packleader.pipeline import state
from tests.support import temp_dir


def _round(n, brief, steps=None):
    return {
        "n": n,
        "brief": brief,
        "brief_sha1": "sha%d" % n,
        "worktree": "wt%d" % n,
        "branch": "br%d" % n,
        "base_sha": "base%d" % n,
        "steps": steps if steps is not None else {},
    }


class B5a2T1MissingLoadTest(unittest.TestCase):
    def test_b5a2_t1_missing_file_returns_default(self):
        with temp_dir(prefix="pl-test-b5a2-t1-") as tmp:
            batch = os.path.join(tmp, "07-demo")
            data = state.load(batch)
            self.assertEqual(
                data, {"schema": 1, "batch": "07-demo", "members": {}}
            )
            self.assertFalse(os.path.exists(os.path.join(batch, "state.json")))


class B5a2T2SaveReloadTest(unittest.TestCase):
    def test_b5a2_t2_save_then_load_roundtrip(self):
        with temp_dir(prefix="pl-test-b5a2-t2-") as tmp:
            batch = os.path.join(tmp, "batch")
            os.mkdir(batch)
            data = state.load(batch)
            num = state.add_round(
                data,
                "app",
                brief="briefs/brief_app_r1.md",
                brief_sha1="abc",
                worktree="wt",
                branch="br",
                base_sha="base",
            )
            self.assertEqual(num, 1)
            state.save(batch, data)
            self.assertFalse(
                os.path.exists(os.path.join(batch, "state.json.tmp"))
            )
            text = Path(os.path.join(batch, "state.json")).read_text(
                encoding="utf-8"
            )
            self.assertTrue(text.endswith("\n"))
            self.assertIn('"schema": 1', text)
            self.assertEqual(state.load(batch), data)


class B5a2T3RoundNumbersTest(unittest.TestCase):
    def test_b5a2_t3_numbers_reuse_highest(self):
        with temp_dir(prefix="pl-test-b5a2-t3-") as tmp:
            data = {"schema": 1, "batch": "b", "members": {}}
            self.assertEqual(
                state.add_round(
                    data,
                    "app",
                    brief="b1",
                    brief_sha1="s1",
                    worktree="w1",
                    branch="br1",
                    base_sha="h1",
                ),
                1,
            )
            self.assertEqual(
                state.add_round(
                    data,
                    "app",
                    brief="b2",
                    brief_sha1="s2",
                    worktree="w2",
                    branch="br2",
                    base_sha="h2",
                ),
                2,
            )
            data["members"]["app"]["rounds"].pop(0)
            self.assertEqual(
                state.add_round(
                    data,
                    "app",
                    brief="b3",
                    brief_sha1="s3",
                    worktree="w3",
                    branch="br3",
                    base_sha="h3",
                ),
                3,
            )
            _ = tmp


class B5a2T4SetStepTest(unittest.TestCase):
    def test_b5a2_t4_set_replace_and_errors(self):
        data = {
            "schema": 1,
            "batch": "b",
            "members": {"app": {"rounds": [_round(1, "brief_app_r1.md")]}},
        }
        with mock.patch.object(
            state, "_utc_now", return_value="2026-12-09T10:00:00Z"
        ):
            state.set_step(data, "app", 1, "put", job="j1")
        self.assertEqual(
            data["members"]["app"]["rounds"][0]["steps"]["put"],
            {"at": "2026-12-09T10:00:00Z", "job": "j1"},
        )
        with mock.patch.object(
            state, "_utc_now", return_value="2026-12-09T11:00:00Z"
        ):
            state.set_step(data, "app", 1, "put", job="j2")
        self.assertEqual(
            data["members"]["app"]["rounds"][0]["steps"]["put"],
            {"at": "2026-12-09T11:00:00Z", "job": "j2"},
        )
        with self.assertRaises(state.StateError) as ctx:
            state.set_step(data, "app", 1, "Put")
        self.assertIn("bad step name", str(ctx.exception))
        self.assertIn("Put", str(ctx.exception))
        with self.assertRaises(state.StateError) as ctx2:
            state.set_step(data, "app", 9, "put")
        self.assertEqual(str(ctx2.exception), "no round 9 for member app")


class B5a2T5BadFilesTest(unittest.TestCase):
    def test_b5a2_t5_bad_state_files_raise(self):
        bad_texts = [
            "{",
            "[]",
            '{"schema": 2, "members": {}}',
            '{"schema": 1, "members": {"app": {"rounds": {}}}}',
        ]
        for i, bad in enumerate(bad_texts):
            with temp_dir(prefix="pl-test-b5a2-t5-%d-" % i) as tmp:
                batch = os.path.join(tmp, "batch")
                os.mkdir(batch)
                Path(os.path.join(batch, "state.json")).write_text(
                    bad, encoding="utf-8", newline="\n"
                )
                with self.assertRaises(state.StateError) as ctx:
                    state.load(batch)
                self.assertTrue(
                    str(ctx.exception).startswith("bad state file"),
                    str(ctx.exception),
                )


class B5a2T6WriteTrackerTest(unittest.TestCase):
    def _data(self):
        return {
            "schema": 1,
            "batch": "b",
            "members": {"app": {"rounds": [_round(1, "brief_app_r1.md")]}},
        }

    def test_b5a2_t6_tracker_append_and_replace(self):
        data = self._data()
        block = state.render(data)
        with temp_dir(prefix="pl-test-b5a2-t6a-") as tmp:
            state.write_tracker(tmp, data)
            self.assertEqual(
                Path(os.path.join(tmp, "tracker.md")).read_text(
                    encoding="utf-8"
                ),
                block,
            )
        with temp_dir(prefix="pl-test-b5a2-t6b-") as tmp:
            Path(os.path.join(tmp, "tracker.md")).write_text(
                "# T\nnotes", encoding="utf-8", newline="\n"
            )
            state.write_tracker(tmp, data)
            self.assertEqual(
                Path(os.path.join(tmp, "tracker.md")).read_text(
                    encoding="utf-8"
                ),
                "# T\nnotes\n" + block,
            )
        with temp_dir(prefix="pl-test-b5a2-t6c-") as tmp:
            old = state.render(
                {
                    "schema": 1,
                    "batch": "b",
                    "members": {
                        "app": {"rounds": [_round(1, "old.md")]}
                    },
                }
            )
            Path(os.path.join(tmp, "tracker.md")).write_text(
                "head\n" + old + "tail\n", encoding="utf-8", newline="\n"
            )
            state.write_tracker(tmp, data)
            self.assertEqual(
                Path(os.path.join(tmp, "tracker.md")).read_text(
                    encoding="utf-8"
                ),
                "head\n" + block + "tail\n",
            )


class B5a2T7RenderTest(unittest.TestCase):
    def test_b5a2_t7_rows_ties_and_dashes(self):
        data = {
            "schema": 1,
            "batch": "b",
            "members": {
                "web": {"rounds": []},
                "app": {
                    "rounds": [
                        _round(
                            2,
                            "x/brief_app_r2.md",
                            steps={
                                "put": {"at": "2026-12-09T10:00:00Z"},
                                "implement": {
                                    "at": "2026-12-09T11:00:00Z"
                                },
                            },
                        )
                    ]
                },
            },
        }
        text = state.render(data)
        self.assertEqual(
            text,
            "<!-- pl:state begin -->\n"
            "| member | round | brief | last step | at |\n"
            "|---|---|---|---|---|\n"
            "| app | 2 | brief_app_r2.md | implement | 2026-12-09T11:00:00Z |\n"
            "<!-- pl:state end -->\n",
        )
        self.assertNotIn("web", text)
        empty = {
            "schema": 1,
            "batch": "b",
            "members": {"app": {"rounds": [_round(1, "brief_app_r1.md")]}},
        }
        self.assertIn(
            "| app | 1 | brief_app_r1.md | - | - |", state.render(empty)
        )
        tied = {
            "schema": 1,
            "batch": "b",
            "members": {
                "app": {
                    "rounds": [
                        _round(
                            1,
                            "brief_app_r1.md",
                            steps={
                                "put": {"at": "2026-12-09T10:00:00Z"},
                                "implement": {
                                    "at": "2026-12-09T10:00:00Z"
                                },
                            },
                        )
                    ]
                }
            },
        }
        self.assertIn(
            "| app | 1 | brief_app_r1.md | implement | 2026-12-09T10:00:00Z |",
            state.render(tied),
        )


class B5a2T8TieSurvivesSaveTest(unittest.TestCase):
    def test_b5a2_t8_tie_survives_save(self):
        with temp_dir(prefix="pl-test-b5a2-t8-") as tmp:
            batch = os.path.join(tmp, "batch")
            os.mkdir(batch)
            data = state.load(batch)
            state.add_round(
                data,
                "app",
                brief="brief_app_r1.md",
                brief_sha1="s1",
                worktree="w1",
                branch="br1",
                base_sha="h1",
            )
            with mock.patch.object(
                state, "_utc_now", return_value="2026-12-09T10:00:00Z"
            ):
                state.set_step(data, "app", 1, "put", job="j1")
                state.set_step(
                    data, "app", 1, "implement", job="j2"
                )
            state.save(batch, data)
            reloaded = state.load(batch)
            self.assertIn(
                "| app | 1 | brief_app_r1.md | implement | 2026-12-09T10:00:00Z |",
                state.render(reloaded),
            )
        self.assertEqual(
            state.latest_step({"zz": {"at": "1"}, "put": {"at": "1"}}),
            ("zz", {"at": "1"}),
        )
        self.assertIsNone(state.latest_step({}))


if __name__ == "__main__":
    unittest.main()
