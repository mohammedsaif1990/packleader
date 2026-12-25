"""BL-219: a cite of another member's file is read at its own ref with --cite-member."""

import os
import unittest
from pathlib import Path

from packleader.judge import cites
from tests.support import temp_dir
from tests.test_judge_run import _git, _run_cli, _write_repo, needs_git


def _commit(folder, name, text):
    Path(folder, name).write_text(text, encoding="utf-8")
    _git("add", name, cwd=folder)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x", cwd=folder)


def _two_members(tmp):
    base = os.path.join(tmp, "base")
    os.makedirs(base)
    paths = _write_repo(base)
    server = os.path.join(tmp, "server")
    os.makedirs(server)
    _git("init", "-q", cwd=server)
    _commit(server, "api.py", "one\ntwo\nthree\n")
    _git("branch", "-f", "ahead", "HEAD", cwd=server)
    _commit(server, "api.py", "one\n")
    toml = Path(base, ".packleader", "product.toml")
    where = Path(server).as_posix()
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[members.server]\npath = "%s"\nbase = "main"\nrole = "api"\n' % where,
        encoding="utf-8",
    )
    doc = Path(paths["doc"])
    cite = "See %s:%d.\n" % ("api.py", 3)
    doc.write_text(cite + doc.read_text(encoding="utf-8"), encoding="utf-8")
    return base, server, str(doc)


@needs_git
class CiteMemberTest(unittest.TestCase):
    def test_another_member_is_read_at_its_ref(self):
        with temp_dir(prefix="pl-test-bl219-") as tmp:
            base, server, doc = _two_members(tmp)
            gate = ["judge", "gate", doc, "--root", base, "--member", "app", "--cite-member"]
            code, out, err = _run_cli(gate + ["server@ahead"])
            self.assertEqual(code, 0, out + err)
            self.assertIn("cites also read: member server at ahead", out)
            code, out, err = _run_cli(gate + ["server"])
            self.assertEqual(code, 1, out + err)
            self.assertIn("beyond end of file", out)
            self.assertIn("(member server at HEAD, ", out)
            code, out, err = _run_cli(gate + ["server@ahead", "--cite-root", server])
            self.assertEqual(code, 0, out + err)

    def test_an_unknown_member_or_ref_is_refused(self):
        with temp_dir(prefix="pl-test-bl219-") as tmp:
            base, _server, doc = _two_members(tmp)
            gate = ["judge", "gate", doc, "--root", base, "--member", "app", "--cite-member"]
            code, _, err = _run_cli(gate + ["nobody"])
            self.assertEqual(code, 2)
            self.assertIn("unknown member nobody", err)
            code, _, err = _run_cli(gate + ["server@nowhere"])
            self.assertEqual(code, 2)
            self.assertIn("ref nowhere is not in", err)


class HintTest(unittest.TestCase):
    def test_the_hint_names_cite_member(self):
        hint = cites.member_hint(["x" + cites.MISSING_NAME], ["app", "server"])
        self.assertIn("--cite-member <id>[@<ref>]", hint)


if __name__ == "__main__":
    unittest.main()
