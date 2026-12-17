"""BL-126a: member_hint note for cites of another member's repository."""

import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_judge_run import _clean_doc, _run_cli, _write_repo, needs_git


class MemberHintTest(unittest.TestCase):
    def test_t1_member_hint(self):
        self.assertTrue(
            cites.member_hint(
                ["zz.txt not found: cite it with its directory"],
                ["app", "srv"],
            ).startswith(
                "note: a cite of a file in another member's repository "
                "(members: app, srv)"
            )
        )
        self.assertEqual(
            cites.member_hint(
                ["zz.txt not found: cite it with its directory"], ["app"]
            ),
            "",
        )
        self.assertEqual(
            cites.member_hint(
                [
                    "zz.txt is ambiguous: found as a/zz.txt, b/zz.txt; "
                    "cite it with its directory"
                ],
                ["app", "srv"],
            ),
            "",
        )

    @needs_git
    def test_t2_two_members_note(self):
        with temp_dir(prefix="pl-test-bl126-") as tmp:
            paths = _write_repo(tmp, two_members=True)
            doc = Path(tmp) / "doc_note.md"
            doc.write_text(
                _clean_doc() + "see zz.txt" + ":%d" % 3 + "\n",
                encoding="utf-8",
            )
            code, out, _ = _run_cli(
                [
                    "judge",
                    "run",
                    str(doc),
                    "--source",
                    paths["source"],
                    "--root",
                    tmp,
                    "--member",
                    "app",
                ]
            )
            self.assertEqual(code, 1)
            self.assertIn(
                "zz.txt not found: cite it with its directory", out
            )
            self.assertIn("cannot be checked here", out)
            self.assertIn("GATE: fail", out)

    @needs_git
    def test_t3_one_member_no_note(self):
        with temp_dir(prefix="pl-test-bl126-") as tmp:
            paths = _write_repo(tmp)
            doc = Path(tmp) / "doc_note.md"
            doc.write_text(
                _clean_doc() + "see zz.txt" + ":%d" % 3 + "\n",
                encoding="utf-8",
            )
            code, out, _ = _run_cli(
                [
                    "judge",
                    "run",
                    str(doc),
                    "--source",
                    paths["source"],
                    "--root",
                    tmp,
                ]
            )
            self.assertEqual(code, 1)
            self.assertIn("zz.txt not found", out)
            self.assertNotIn("cannot be checked here", out)


if __name__ == "__main__":
    unittest.main()
