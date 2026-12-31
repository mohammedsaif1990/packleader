"""BL-279: `--beside` names an index without the version, and --wait tries again."""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from packleader import upgrade, upgrade_beside
from tests.support import temp_dir
from tests.test_bl264 import _cli

NO_VERSION = """\
  x No solution found when resolving dependencies:
  `-> Because there is no version of packleader==9.9.9 and you require
      packleader==9.9.9, we can conclude that your requirements are
      unsatisfiable.
"""


class IndexTest(unittest.TestCase):
    def _install(self, tmp, *argv, says=(), known=(True,)):
        """Run the command: uv fails with each text of `says` in turn and then works; `known` is what the index says."""
        texts, looks, built = list(says), list(known), []
        self.waits = []

        def uv_run(argv, extra=None):
            if texts:
                return SimpleNamespace(returncode=1, stdout="", stderr=texts.pop(0))
            built.append(argv[-1])
            return SimpleNamespace(returncode=0, stdout="", stderr="Installed 2 executables\n")

        with mock.patch.object(upgrade, "in_index", side_effect=lambda *_: looks.pop(0) if looks else True), \
                mock.patch.object(upgrade, "installed", return_value="0.1"), \
                mock.patch.object(upgrade, "tool_python", return_value=None), \
                mock.patch.object(upgrade, "_uv_run", side_effect=uv_run), \
                mock.patch.object(upgrade_beside, "places", return_value=(Path(tmp), Path(tmp) / "versions")), \
                mock.patch.object(upgrade_beside, "answers", side_effect=lambda *_: bool(built)), \
                mock.patch.object(upgrade_beside, "swap"), \
                mock.patch.object(upgrade_beside, "_run", return_value=(0, "not installed\n")), \
                mock.patch.object(upgrade.time, "sleep", side_effect=self.waits.append), \
                mock.patch.dict(os.environ, {"PACKLEADER_UV": "uv"}):
            return _cli("--beside", "--version", "9.9.9", *argv)

    def test_bl279_t1_an_older_copy_of_the_index_is_named(self):
        with temp_dir(prefix="pl-test-bl279-t1-") as tmp:
            found = self._install(tmp, says=[NO_VERSION])
        self.assertEqual(found, (4, "index: 9.9.9 not in the PyPI index yet\n", ""))
        self.assertEqual(self.waits, [])

    def test_bl279_t2_wait_tries_again_until_uv_finds_it(self):
        with temp_dir(prefix="pl-test-bl279-t2-") as tmp:
            code, out, err = self._install(tmp, "--wait", "30", says=[NO_VERSION], known=[False, True])
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.waits, [upgrade.POLL_S] * 2)
        self.assertEqual(out.count("waiting: index\n"), 1)
        self.assertIn("installed: packleader==9.9.9 in ", out)

    def test_bl279_t3_another_failure_of_uv_is_still_an_error(self):
        with temp_dir(prefix="pl-test-bl279-t3-") as tmp:
            code, out, err = self._install(tmp, "--wait", "30", says=["error: No space left on device\n"])
        self.assertEqual((code, out, self.waits), (2, "", []))
        self.assertIn("nothing changed: error: No space left on device", err)


if __name__ == "__main__":
    unittest.main()
