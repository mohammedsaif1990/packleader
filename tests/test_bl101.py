"""BL-101a: batch_dir help names the folder pl plan new made."""

import contextlib
import io
import unittest

from packleader import cli


class BatchDirHelpTest(unittest.TestCase):
    def test_batch_dir_help_names_audit_folder(self):
        commands = [
            "put",
            "implement",
            "gate",
            "verify",
            "commit",
            "rebase",
            "round",
            "_role-run",
        ]
        for name in commands:
            with self.subTest(command=name):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    with self.assertRaises(SystemExit):
                        cli._build_parser().parse_args([name, "--help"])
                collapsed = " ".join(out.getvalue().split())
                self.assertIn("audit folder made by pl plan new", collapsed)


if __name__ == "__main__":
    unittest.main()
