"""BL-46 + BL-48 round 1 (audit/35): gate phrase wrap, canary temp-dir leak."""

import glob
import io
import os
import tempfile
import unittest

from packleader.judge import gate
from tests.test_judge_gate import _clean_doc


class BL4648GateWrapTest(unittest.TestCase):
    def test_bl4648_t1_phrase_split_across_lines(self):
        doc_split_red = _clean_doc().replace(
            "## Do", "- T2 checks `z`. Red on\n  base: yes.\n## Do"
        )
        self.assertEqual(gate.check(doc_split_red, ["."]), [])
        doc_split_guard = _clean_doc().replace(
            "## Do",
            "- T2 checks `z`, regression\n  guard (passes on base)\n## Do",
        )
        self.assertEqual(gate.check(doc_split_guard, ["."]), [])
        doc_missing = _clean_doc().replace(
            "## Do", "- T2 checks `z`.\n## Do"
        )
        self.assertIn(
            'test T2 has no "Red on base:" clause (a test that passes on base on purpose '
            'says "Regression guard (passes on base)" instead)',
            gate.check(doc_missing, ["."]),
        )


class BL4648CanaryCwdLeakTest(unittest.TestCase):
    def test_bl4648_t2_bl28_t6_leaves_no_temp_dir(self):
        pattern = os.path.join(
            tempfile.gettempdir(), "pl-test-bl28-t6-cwd-*"
        )
        before = set(glob.glob(pattern))
        suite = unittest.TestLoader().loadTestsFromName(
            "tests.test_canary.BL28Test."
            "test_bl28_t6_identity_independent_of_cwd"
        )
        result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
        self.assertTrue(result.wasSuccessful())
        after = set(glob.glob(pattern))
        self.assertEqual(after - before, set())


if __name__ == "__main__":
    unittest.main()
