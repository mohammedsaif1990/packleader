"""BL-192: `pl judge run` says in one line that its job did not start."""

import unittest
from pathlib import Path
from unittest import mock

from packleader import jobs
from packleader.judge.history import history_file
from packleader.judge.run import checkouts
from tests.support import temp_dir
from tests.test_judge_run import _run_cli, _write_repo


class JudgeStartFailsTest(unittest.TestCase):
    def _judge(self, root, error):
        with mock.patch(
            "packleader.agents.template.run_agent", side_effect=error
        ):
            return _run_cli([
                "judge", "run", str(root / "doc.md"),
                "--source", str(root / "source.md"), "--root", str(root),
            ])

    def test_bl192_t1_start_error_is_one_line(self):
        for error in (
            jobs.JobError("job did not start: no j1.out after 60 s"),
            PermissionError("no access to the jobs folder"),
        ):
            with self.subTest(error=type(error).__name__):
                with temp_dir(prefix="pl-test-bl192-") as tmp:
                    root = Path(tmp)
                    _write_repo(tmp)
                    code, out, err = self._judge(root, error)
                    self.assertEqual(code, 2)
                    self.assertEqual(err, "packleader: error: %s\n" % error)
                    self.assertNotIn("RESULT:", out)
                    # No try is used up and no prompt file stays behind.
                    self.assertFalse(
                        history_file(tmp, str(root / "doc.md")).exists()
                    )
                    self.assertTrue(checkouts(tmp).is_dir())
                    self.assertEqual(
                        list(checkouts(tmp).rglob(".pl-judge-prompt-*")), []
                    )


if __name__ == "__main__":
    unittest.main()
