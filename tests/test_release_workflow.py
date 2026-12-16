"""PyPI release workflow content (Do 1, test T1)."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class ReleaseWorkflowTest(unittest.TestCase):
    def test_rel_t1_release_workflow_content(self):
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        for needle in (
            'tags: ["v*"]',
            "environment: pypi",
            "id-token: write",
            "pypa/gh-action-pypi-publish@release/v1",
            "python -m unittest discover -s tests",
            "GITHUB_REF_NAME",
            "needs: build",
            "needs: publish",
            "tomllib",
            "exit 1",
            "gh release view",
            "--generate-notes",
            "--notes-file",
            "scripts/changelog_section.py",
            "--verify-tag",
            "contents: write",
            "scripts/stdlib_check.py",
        ):
            self.assertIn(needle, text)
        for needle in (
            "password",
            "PYPI_TOKEN",
            "secrets.",
        ):
            self.assertNotIn(needle, text)
        self.assertNotIn("\r", text)


if __name__ == "__main__":
    unittest.main()
