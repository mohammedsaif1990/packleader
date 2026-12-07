"""npm launcher and release versions in step (Do 4, tests T1-T5)."""

import json
import re
import shutil
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

import packleader


def read_text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def jobs_of(text):
    parts = re.split(r"(?m)^  ([a-z-]+):$", text)
    return dict(zip(parts[1::2], parts[2::2]))


class ReleaseVersionsTest(unittest.TestCase):
    def test_npm_t1_package_version(self):
        pkg = json.loads(read_text("npm/package.json"))
        project = tomllib.loads(read_text("pyproject.toml"))["project"]
        self.assertEqual(pkg["name"], "packleader")
        self.assertEqual(pkg["version"], project["version"])
        self.assertEqual(pkg["version"], packleader.__version__)
        self.assertEqual(pkg["description"], project["description"])

    def test_npm_t2_package_files(self):
        pkg = json.loads(read_text("npm/package.json"))
        self.assertEqual(
            pkg["bin"],
            {"pl": "bin/packleader.js", "packleader": "bin/packleader.js"},
        )
        launcher = ROOT / "npm" / "bin" / "packleader.js"
        self.assertTrue(launcher.is_file())
        self.assertEqual(
            launcher.read_text(encoding="utf-8").splitlines()[0],
            "#!/usr/bin/env node",
        )
        self.assertEqual(pkg["files"], ["bin/", "README.md", "LICENSE"])
        for name in ("bin/packleader.js", "README.md", "LICENSE"):
            self.assertTrue((ROOT / "npm" / name).is_file(), name)
        self.assertEqual(
            (ROOT / "npm" / "LICENSE").read_bytes(),
            (ROOT / "LICENSE").read_bytes(),
        )
        self.assertNotIn("author", pkg)

    def test_npm_t3_launcher_content(self):
        text = read_text("npm/bin/packleader.js")
        for needle in (
            "uvx",
            "pipx",
            "PACKLEADER_SPEC",
            '"-m", "packleader"',
            "packleader==${version}",
        ):
            self.assertIn(needle, text)
        node = shutil.which("node")
        if node is None:
            self.skipTest("node not on PATH")
        proc = subprocess.run(
            [node, "--check", str(ROOT / "npm" / "bin" / "packleader.js")],
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0)

    def test_npm_t4_release_jobs(self):
        jobs = jobs_of(read_text(".github/workflows/release.yml"))
        npm_block = jobs["npm"]
        for needle in (
            "needs: publish",
            "id-token: write",
            "npm publish --access public",
            "working-directory: npm",
            "environment: npm",
        ):
            self.assertIn(needle, npm_block)
        release_block = jobs["github-release"]
        self.assertIn("needs: npm", release_block)
        self.assertNotIn("needs: publish", release_block)

    def test_npm_t5_launcher_errors(self):
        text = read_text("npm/bin/packleader.js")
        for needle in (
            "ENOENT",
            "could not start:",
            "docs.astral.sh/uv",
            "import packleader",
        ):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
