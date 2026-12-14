"""Opt-in auto install tests (BL-88b)."""

import contextlib
import os
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packleader import offer, rules, upgrade
from tests.support import temp_dir


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


@contextlib.contextmanager
def _env(policy_path):
    with mock.patch.dict(os.environ, {"PACKLEADER_USER_POLICY": policy_path}):
        os.environ.pop("PACKLEADER_NO_UPDATE_CHECK", None)
        yield


class TestOfferAuto(unittest.TestCase):
    def test_bl88b_t1_no_policy_means_offer_only(self):
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            missing = str(Path(pol) / "policy.toml")
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.19"
            ), mock.patch(
                "packleader.offer._spawn"
            ) as m_spawn:
                with _env(missing):
                    line = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertNotEqual(line, "")
                    self.assertNotIn("\n", line)
                    self.assertIn("pl upgrade install", line)
                    m_spawn.assert_not_called()
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, '[update]\nauto_pl = "yes"\n')
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.19"
            ), mock.patch(
                "packleader.offer._spawn"
            ) as m_spawn:
                with _env(path):
                    line = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertNotEqual(line, "")
                    self.assertNotIn("\n", line)
                    self.assertIn("pl upgrade install", line)
                    m_spawn.assert_not_called()

    def test_bl88b_t2_auto_pl_spawns_once_a_day(self):
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, "[update]\nauto_pl = true\n")
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.19"
            ), mock.patch(
                "packleader.offer._spawn"
            ) as m_spawn:
                with _env(path):
                    first = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertNotEqual(first, "")
                    self.assertNotIn("\n", first)
                    self.assertIn("0.0.19", first)
                    self.assertIn("installing in the background", first)
                    self.assertEqual(m_spawn.call_count, 1)
                    argv = m_spawn.call_args[0][0]
                    self.assertEqual(argv[0], sys.executable)
                    self.assertEqual(
                        argv[1:5],
                        ["-m", "packleader", "upgrade", "install"],
                    )
                    self.assertIn("--version", argv)
                    self.assertIn("0.0.19", argv)
                    self.assertIn("--wait", argv)
                    self.assertIn("30", argv)
                    second = offer.message(tmp, home=tmp2, now=1000.0 + 3600)
                    self.assertEqual(second, "")
                    self.assertEqual(m_spawn.call_count, 1)
                    third = offer.message(tmp, home=tmp2, now=1000.0 + 90000)
                    self.assertNotEqual(third, "")
                    self.assertIn("installing in the background", third)
                    self.assertEqual(m_spawn.call_count, 2)

    def test_bl88b_t3_spawn_failure_falls_back_to_offer(self):
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, "[update]\nauto_pl = true\n")
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.19"
            ), mock.patch(
                "packleader.offer._spawn", side_effect=OSError("nope")
            ):
                with _env(path):
                    line = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertNotEqual(line, "")
                    self.assertNotIn("\n", line)
                    self.assertIn("pl upgrade install", line)
                    self.assertNotIn("installing", line)

    def test_bl88b_t4_auto_rules_installs(self):
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, "[update]\nauto_rules = true\n")
            _write(
                str(Path(tmp) / "CLAUDE.md"),
                "before\n<!-- packleader:rules begin v7 -->\nold\n<!-- packleader:rules end -->\nafter\n",
            )
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._spawn"
            ) as m_spawn:
                with _env(path):
                    line = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertNotEqual(line, "")
                    self.assertNotIn("\n", line)
                    self.assertIn("v7", line)
                    self.assertIn("installed by auto_rules", line)
                    m_spawn.assert_not_called()
            with open(
                Path(tmp) / "CLAUDE.md", "r", encoding="utf-8", newline=""
            ) as handle:
                text = handle.read()
            self.assertEqual(
                text.count(
                    "<!-- packleader:rules begin v%d -->"
                    % rules.RULES_VERSION
                ),
                1,
            )
            self.assertNotIn("begin v7", text)
            self.assertTrue(text.startswith("before\n"))
            self.assertTrue(text.endswith("after\n"))

    def test_bl88b_t5_auto_rules_failure_falls_back(self):
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, "[update]\nauto_rules = true\n")
            before = "before\n<!-- packleader:rules begin v7 -->\nold\n<!-- packleader:rules end -->\nafter\n"
            _write(str(Path(tmp) / "CLAUDE.md"), before)
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._spawn"
            ), mock.patch(
                "packleader.rules.install", side_effect=OSError("ro")
            ):
                with _env(path):
                    line = offer.message(tmp, home=tmp2, now=1000.0)
                    self.assertNotEqual(line, "")
                    self.assertNotIn("\n", line)
                    self.assertIn("pl rules install", line)
                    self.assertNotIn("installed by auto_rules", line)
            with open(
                Path(tmp) / "CLAUDE.md", "r", encoding="utf-8", newline=""
            ) as handle:
                self.assertEqual(handle.read(), before)

    def test_bl88b_t6_no_marker_never_touched(self):
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, "[update]\nauto_rules = true\n")
            _write(str(Path(tmp) / "CLAUDE.md"), "plain\n")
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._spawn"
            ) as m_spawn:
                with _env(path):
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=1000.0), ""
                    )
                    m_spawn.assert_not_called()
            with open(
                Path(tmp) / "CLAUDE.md", "r", encoding="utf-8", newline=""
            ) as handle:
                self.assertEqual(handle.read(), "plain\n")
        with temp_dir() as tmp, temp_dir() as tmp2, temp_dir() as pol:
            path = str(Path(pol) / "policy.toml")
            _write(path, "[update]\nauto_rules = true\n")
            with mock.patch(
                "packleader.offer._installed", return_value="0.0.18"
            ), mock.patch(
                "packleader.upgrade.latest", return_value="0.0.18"
            ), mock.patch(
                "packleader.offer._spawn"
            ) as m_spawn:
                with _env(path):
                    self.assertEqual(
                        offer.message(tmp, home=tmp2, now=1000.0), ""
                    )
                    m_spawn.assert_not_called()
            self.assertFalse((Path(tmp) / "CLAUDE.md").exists())


if __name__ == "__main__":
    unittest.main()
