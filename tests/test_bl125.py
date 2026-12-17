"""Spark round 1 (BL-125a): config check names a remote member without judge_path."""

import unittest

from packleader import config


class JudgePathNoteTest(unittest.TestCase):
    def test_bl125_t1_remote_member_without_judge_path(self):
        self.assertEqual(
            config.notes(
                {"roles": {"implementer": {"agent": "claude"}},
                 "members": {"api": {"host": "box", "test_cmd": "x"}}}
                ),
            ["members.api.judge_path is not set: member api is on host box, "
             "so pl judge run cannot read its repository on this machine "
             "(set judge_path to a clone of it here; "
             "path stays the repository on the host)"],
        )

    def test_bl125_t2_quiet_cases(self):
        self.assertEqual(
            config.notes(
                {"roles": {"implementer": {"agent": "claude"}},
                 "members": {"api": {"host": "box", "test_cmd": "x",
                                     "judge_path": "C:/clone"}}}
            ),
            [],
        )
        self.assertEqual(
            config.notes(
                {"roles": {"implementer": {"agent": "claude"}},
                 "members": {"api": {"host": "local", "test_cmd": "x"}}}
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
