"""BL-269: an id inside a range under Ongoing counts as under way."""

import unittest

from packleader import nag
from tests.test_bl237 import _run

ITEMS = ["BL-%d item" % number for number in (264, 265, 266, 267, 268)]


def _offered(text):
    kept = nag._not_under_way(ITEMS, "**Ongoing:**\n- %s\n\n**Done:**\n- BL-264" % text)
    return [int(item[3:6]) for item in kept]


class RangeTest(unittest.TestCase):
    def test_bl269_t1_every_id_of_a_range_is_under_way(self):
        dash, long_dash, dots = chr(0x2013), chr(0x2014), chr(0x2026)
        for text in (
            "the judges on BL-265 to BL-267", "BL-265 to 267", "BL-265 through BL-267",
            "**BL-265** to **BL-267**: the brief", "`BL-265` to `BL-267`", "BL-265-267", "BL-265..267", "BL-265 - BL-267", "BL-265%s267" % dash,
            "BL-265 %s BL-267" % long_dash, "BL-265%sBL-267" % dots, "BL-265 until BL-267", "BL-265...267", "BL-265/266/267",
        ):
            self.assertEqual(_offered(text), [264, 268], text)

    def test_bl269_t2_other_numbers_add_nothing(self):
        for text in (
            "BL-265 - 267 tests ran", "BL-265 to 9999", "BL-265 to 3 judges", "BL-265 and 267 more lines", "BL-265, then 267",
            "BL-265 to AB-267", "BL-265 to BL-263",
        ):
            self.assertEqual(_offered(text), [264, 266, 267, 268], text)

    def test_bl269_t3_the_hook_does_not_offer_an_id_inside_a_range(self):
        backlog = "- [ ] BL-6 alpha\n- [ ] BL-7 beta\n- [ ] BL-8 gamma\n- [ ] BL-9 delta\n"
        reason = _run(self, backlog, "**Ongoing:**\n- three judges on the brief for BL-6 to BL-8\n\n**Done:**\n- the brief")
        self.assertIn("- BL-9 delta", reason)
        self.assertNotIn("- BL-7 beta", reason)


if __name__ == "__main__":
    unittest.main()
