"""Installed-release check (Do 4, tests T11-T12)."""

import importlib.metadata
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packleader import install_check


class StatusTest(unittest.TestCase):
    def test_b1b_t11_status_source_editable_release(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-install-") as tmp:
            repo = Path(tmp) / "repo"
            (repo / "packleader").mkdir(parents=True)
            (repo / ".git").mkdir()
            (repo / "pyproject.toml").write_text(
                '[project]\nname = "packleader"\n', encoding="utf-8"
            )
            pkg = repo / "packleader" / "__init__.py"
            pkg.write_text("", encoding="utf-8")
            dist = mock.Mock()
            dist.read_text.return_value = None
            self.assertEqual(
                "source",
                install_check.status(
                    package_file=str(pkg), dist_lookup=lambda name: dist
                ),
            )
        with tempfile.TemporaryDirectory(prefix="pl-test-install-") as tmp:
            plain = Path(tmp) / "plain" / "packleader" / "__init__.py"
            plain.parent.mkdir(parents=True)
            plain.write_text("", encoding="utf-8")
            editable = mock.Mock()
            editable.read_text.return_value = '{"dir_info": {"editable": true}}'
            self.assertEqual(
                "editable",
                install_check.status(
                    package_file=str(plain), dist_lookup=lambda name: editable
                ),
            )
            released = mock.Mock()
            released.read_text.return_value = None
            self.assertEqual(
                "release",
                install_check.status(
                    package_file=str(plain), dist_lookup=lambda name: released
                ),
            )

            def missing(name):
                raise importlib.metadata.PackageNotFoundError

            self.assertEqual(
                "source",
                install_check.status(
                    package_file=str(plain), dist_lookup=missing
                ),
            )


class WarningsTest(unittest.TestCase):
    def test_b1b_t12_warnings_pin_and_dev(self):
        self.assertEqual(
            [], install_check.warnings("0.0.1", running="0.0.1", state="release")
        )
        self.assertEqual(
            [
                "this product pins packleader 0.2.0 but 0.0.1 is running"
                " (install: uv tool install packleader==0.2.0)"
            ],
            install_check.warnings("0.2.0", running="0.0.1", state="release"),
        )
        with mock.patch.dict(os.environ):
            os.environ.pop("PL_DEV", None)
            got = install_check.warnings("0.0.1", running="0.0.1", state="source")
        self.assertEqual(
            [
                "running from a source checkout, not an installed release"
                " (install: uv tool install packleader==0.0.1)"
            ],
            got,
        )
        with mock.patch.dict(os.environ, {"PL_DEV": "1"}):
            self.assertEqual(
                [],
                install_check.warnings(
                    "0.0.1", running="0.0.1", state="source"
                ),
            )


class VenvInsideProjectTest(unittest.TestCase):
    def test_b1b_t21_venv_inside_other_project_is_release(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-install-") as tmp:
            proj = Path(tmp) / "proj"
            (proj / ".git").mkdir(parents=True)
            (proj / "pyproject.toml").write_text(
                '[project]\nname = "myproj"\n', encoding="utf-8"
            )
            pkg = (
                proj / ".venv" / "Lib" / "site-packages" / "packleader"
                / "__init__.py"
            )
            pkg.parent.mkdir(parents=True)
            pkg.write_text("", encoding="utf-8")
            dist = mock.Mock()
            dist.read_text.return_value = None
            self.assertEqual(
                "release",
                install_check.status(
                    package_file=str(pkg), dist_lookup=lambda name: dist
                ),
            )
        with tempfile.TemporaryDirectory(prefix="pl-test-install-") as tmp:
            proj = Path(tmp) / "proj"
            (proj / ".git").mkdir(parents=True)
            (proj / "pyproject.toml").write_text(
                "not = = toml\n", encoding="utf-8"
            )
            pkg = (
                proj / ".venv" / "Lib" / "site-packages" / "packleader"
                / "__init__.py"
            )
            pkg.parent.mkdir(parents=True)
            pkg.write_text("", encoding="utf-8")
            dist = mock.Mock()
            dist.read_text.return_value = None
            self.assertEqual(
                "release",
                install_check.status(
                    package_file=str(pkg), dist_lookup=lambda name: dist
                ),
            )


if __name__ == "__main__":
    unittest.main()
