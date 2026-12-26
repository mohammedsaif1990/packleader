"""`pl drive next` says how to record a review (BL-226)."""

import unittest

from packleader import drive


class ReviewStepTest(unittest.TestCase):
    def test_bl226_t1_the_review_step_names_the_command_that_records_it(self):
        rnd = {"steps": {"commit": {"sha": "abc123"}}}
        found = drive.next_step("batch", "app", 2, rnd, False, ".")
        self.assertEqual(found["action"], "review")
        self.assertIsNone(found["command"])
        self.assertIn("pl drive review batch --member app --round 2 --from FILE", found["why"])

    def test_bl226_t2_no_root_is_added_because_review_takes_none(self):
        rnd = {"steps": {"commit": {"sha": "abc123"}}}
        found = drive.next_step("batch", "app", 1, rnd, False, "../p")
        self.assertTrue(found["why"].endswith("(the review JSON; without one, --real COUNT)"), found["why"])
        self.assertNotIn("--root", found["why"])


if __name__ == "__main__":
    unittest.main()
