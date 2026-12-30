"""BL-264: a new version is installed beside the one that runs, and only the launchers are swapped."""

import io
import os
import shutil
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from packleader import cli, install_check, upgrade, upgrade_beside
from tests.support import temp_dir

PL, LONG = upgrade_beside._file("pl"), upgrade_beside._file("packleader")


def _launchers(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    for name in (PL, LONG):
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def _cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["upgrade", "install", *argv])
    return code, out.getvalue(), err.getvalue()


class SwapTest(unittest.TestCase):
    def test_bl264_t1_a_running_launcher_is_set_aside_and_runs_on(self):
        with temp_dir(prefix="pl-test-bl264-t1-") as tmp:
            target, made = _launchers(Path(tmp) / "bin", "old"), _launchers(Path(tmp) / "made", "new")
            if os.name == "nt":
                program = Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE"
                argv = [str(target / PL), "-n", "60", "127.0.0.1"]
            else:
                program, argv = shutil.which("sleep"), [str(target / PL), "60"]
            shutil.copy2(program, target / PL)
            running = subprocess.Popen(argv, stdout=subprocess.DEVNULL)
            try:
                upgrade_beside.swap(made, target)
                self.assertEqual((target / PL).read_text(encoding="utf-8"), "new")
                self.assertEqual((target / LONG).read_text(encoding="utf-8"), "new")
                self.assertIsNone(running.poll())
                self.assertEqual(len(list(target.glob(PL + ".old-*"))), 1)
            finally:
                running.kill()
                running.wait()
            upgrade_beside.clean(target, Path(tmp) / "none", "2.0")
            self.assertEqual(sorted(path.name for path in target.iterdir()), sorted([PL, LONG]))

    def test_bl264_t2_a_failed_swap_puts_the_old_ones_back(self):
        with temp_dir(prefix="pl-test-bl264-t2-") as tmp:
            target, made = _launchers(Path(tmp) / "bin", "old"), _launchers(Path(tmp) / "made", "new")
            real, calls = os.rename, []

            def rename(src, dst):
                calls.append(dst)
                if len(calls) == 4:
                    raise PermissionError("in use")
                real(src, dst)

            with mock.patch.object(upgrade_beside.os, "rename", side_effect=rename):
                with self.assertRaisesRegex(upgrade.UpgradeError, "the old ones stay: in use"):
                    upgrade_beside.swap(made, target)
            self.assertEqual(sorted(path.name for path in target.iterdir()), sorted([PL, LONG]))
            self.assertEqual([(target / name).read_text(encoding="utf-8") for name in (PL, LONG)], ["old", "old"])


class InstallTest(unittest.TestCase):
    def _install(self, tmp, said, shown="not installed\n"):
        target, root = _launchers(Path(tmp) / "bin", "old"), Path(tmp) / upgrade_beside.FOLDER
        asked, self.ran = [], []

        def uv_run(argv, extra=None):
            asked.append((argv, extra))
            _launchers(Path(extra["UV_TOOL_BIN_DIR"]), "new")
            return SimpleNamespace(returncode=0, stdout="", stderr="Installed 2 executables\n")

        def run(argv):
            self.ran.append(" ".join(argv[1:]))
            return 0, said if argv[1:] == ["--version"] else shown

        with mock.patch.object(upgrade_beside, "places", return_value=(target, root)), \
                mock.patch.object(upgrade, "_uv_run", side_effect=uv_run), \
                mock.patch.object(upgrade_beside, "_run", side_effect=run):
            try:
                return upgrade_beside.install("uv", "2.0"), target, root, asked
            except upgrade.UpgradeError as exc:
                return str(exc), target, root, asked

    def test_bl264_t3_the_version_is_built_apart_and_checked_before_the_swap(self):
        with temp_dir(prefix="pl-test-bl264-t3-") as tmp:
            lines, target, root, asked = self._install(tmp, "packleader 2.0\n")
            home = root / "2.0"
            self.assertEqual(asked[0][1], {"UV_TOOL_DIR": str(home), "UV_TOOL_BIN_DIR": str(home / "bin")})
            self.assertEqual(asked[0][0][-1], "packleader==2.0")
            self.assertEqual((target / PL).read_text(encoding="utf-8"), "new")
            self.assertTrue(lines[-1].startswith("installed: packleader==2.0 in "), lines)
        with temp_dir(prefix="pl-test-bl264-t3b-") as tmp:
            said, target, _root, _asked = self._install(tmp, "packleader 1.0\n")
            self.assertIn("nothing changed", said)
            self.assertEqual((target / PL).read_text(encoding="utf-8"), "old")

    def test_bl264_t8_a_scheduled_check_moves_to_the_new_version(self):
        cron = "$ crontab -l\n*/30 * * * * /x/python -m packleader nag scan # packleader-nag-scan\n"
        for shown, moves in (("installed\n", True), (cron, True), ("$ crontab -l\nnot installed\n", False)):
            with temp_dir(prefix="pl-test-bl264-t8-") as tmp:
                self._install(tmp, "packleader 2.0\n", shown)
                self.assertEqual("nag schedule install" in self.ran, moves, shown)

    def test_bl264_t4_only_old_unused_versions_are_removed(self):
        with temp_dir(prefix="pl-test-bl264-t4-") as tmp:
            root = Path(tmp) / upgrade_beside.FOLDER
            for name in ("1.0", "1.1", "1.2", "2.0"):
                (root / name).mkdir(parents=True)
                if name != "1.2":
                    then = time.time() - upgrade_beside.KEEP_S - 60
                    os.utime(root / name, (then, then))
            used = "7 1 %s -m packleader" % (root / "1.1" / "packleader" / "python").as_posix()
            with mock.patch.object(upgrade_beside, "_run", return_value=(0, used)):
                gone = upgrade_beside.clean(Path(tmp), root, "2.0")
            self.assertEqual(gone, ["1.0"])
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["1.1", "1.2", "2.0"])

    def test_bl264_t5_a_round_starts_its_steps_with_its_own_version(self):
        with temp_dir(prefix="pl-test-bl264-t5-") as tmp:
            home = _launchers(Path(tmp), "own")
            with mock.patch.object(sys, "prefix", str(home)), mock.patch.object(sys, "executable", str(home / "python")):
                with mock.patch.object(install_check.shutil, "which", return_value="on-path"):
                    self.assertEqual(install_check.launcher(), "on-path")
                    (home / "uv-receipt.toml").write_text("", encoding="utf-8")
                    self.assertEqual(install_check.launcher(), str(home / PL))

    def test_bl264_t7_the_own_launcher_is_not_kept_open(self):
        # A look through sys.path opens the running launcher, a zip, and Windows then refuses to rename it.
        with temp_dir(prefix="pl-test-bl264-t7-") as tmp:
            package = Path(tmp) / "site" / "packleader"
            package.mkdir(parents=True)
            info = package.parent / "packleader-9.9.9.dist-info"
            info.mkdir()
            (info / "METADATA").write_text("Metadata-Version: 2.1\nName: packleader\nVersion: 9.9.9\n", encoding="utf-8")
            with mock.patch.object(install_check.importlib.metadata, "distribution", side_effect=AssertionError("sys.path")):
                self.assertEqual(install_check.status(package_file=str(package / "__init__.py")), "release")

    def test_bl264_t6_the_command_line_asks_nobody_to_stop(self):
        with mock.patch.object(upgrade, "in_index", return_value=True), \
                mock.patch.object(upgrade, "tool_python", return_value=None), \
                mock.patch.object(upgrade, "installed", return_value="0.1"), \
                mock.patch.object(upgrade, "busy", side_effect=AssertionError("asked")), \
                mock.patch.dict(os.environ, {"PACKLEADER_UV": "uv"}):
            with mock.patch.object(upgrade_beside, "install", return_value=["installed: x"]) as install:
                self.assertEqual(_cli("--beside", "--version", "9.9.9"), (0, "installed: x\n", ""))
            install.assert_called_once_with("uv", "9.9.9", None)
            code, _out, err = _cli("--beside", "--version", "9.9.9", "--tool", "radarhound")
        self.assertEqual(code, 2)
        self.assertIn("--beside is for packleader only", err)


if __name__ == "__main__":
    unittest.main()
