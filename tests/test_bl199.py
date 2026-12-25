"""One tracker row for each round in flight (BL-199) and the owner-only asks on live systems (BL-196)."""

import unittest

from packleader import nag_model
from packleader.pipeline import state


def _round(n, tree, *steps):
    return {
        "n": n,
        "brief": "audit/7-x/brief_app_r%d.md" % n,
        "worktree": tree,
        "steps": {name: {"at": "2026-12-25T10:0%d:00Z" % n} for name in steps},
    }


def _rows(*rounds):
    text = state.render({"schema": 1, "batch": "7-x", "members": {"app": {"rounds": list(rounds)}}})
    return [[cell.strip() for cell in line.split("|")[2:5:2]] for line in text.splitlines()[3:-1]]


class TrackerTest(unittest.TestCase):
    def test_bl199_t1_two_worktrees_in_flight_give_two_rows(self):
        rows = _rows(_round(1, "a", "put", "implement"), _round(2, "b", "put"))
        self.assertEqual(rows, [["1", "implement"], ["2", "put"]])

    def test_bl199_t2_older_and_committed_rounds_give_no_row(self):
        rows = _rows(
            _round(1, "a", "put", "implement", "commit"),
            _round(2, "b", "put", "implement"),
            _round(3, "b", "put", "implement", "commit"),
            _round(4, "c", "put", "implement", "commit"),
        )
        self.assertEqual(rows, [["4", "commit"]])


class OwnerOnlyTest(unittest.TestCase):
    def test_bl196_t3_live_systems_and_business_records_are_owner_only(self):
        start = nag_model.QUESTION.index("Owner-only asks are: ")
        end = nag_model.QUESTION.index(". Answer yes only if ")
        asks = nag_model.QUESTION[start:end].split("; ")
        self.assertIn(
            "changing, stopping or starting anything on a live server or production system, "
            "or a program the writer did not start",
            asks,
        )
        self.assertIn("correcting business records or customer data", asks)
        # 0.5 again (BL-204): the owner wants at least 80 percent of the replies that should go on to be sent back.
        self.assertEqual(nag_model.THRESHOLD, 0.5)


if __name__ == "__main__":
    unittest.main()
