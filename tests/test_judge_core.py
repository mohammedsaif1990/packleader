"""Judge core tests: prompt builder and computed score (B4a)."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from tests.support import temp_dir

from packleader import cli
from packleader.judge import prompt, score, template


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _defect(cat, sev, where="w", problem="p", fix="f"):
    return {
        "cat": cat,
        "sev": sev,
        "where": where,
        "problem": problem,
        "fix": fix,
    }


class JudgeCoreTest(unittest.TestCase):
    def test_b4a_t1_build_placeholders(self):
        text = prompt.build(
            "Use {x} here",
            "1. ask {y}",
            "/r",
            "b",
            "abc",
            rules="R1",
        )
        self.assertIn(
            "Repository to check against: /r (branch b, HEAD abc).", text
        )
        self.assertIn("Use {x} here", text)
        self.assertIn("1. ask {y}", text)
        self.assertIn("R1", text)
        self.assertNotIn("{repo_path}", text)
        self.assertTrue(text.endswith("\n"))
        self.assertFalse(text.endswith("\n\n"))
        defaulted = prompt.build("d", "s", "/r", "b", "abc", rules="")
        self.assertIn("none beyond the repo's own instructions", defaulted)

    def test_b4a_t2_unknown_placeholder_and_verbatim(self):
        with mock.patch.object(
            prompt, "PROMPT", "hi {extra} end"
        ):
            with self.assertRaises(prompt.PromptError) as ctx:
                prompt.build("d", "s", "/r", "b", "abc")
        self.assertIn("extra", str(ctx.exception))
        text = prompt.build(
            "plain",
            "see {document}",
            "/r",
            "b",
            "abc",
            rules="use {x}",
        )
        self.assertIn("see {document}", text)
        self.assertIn("use {x}", text)

    def test_b4a_t3_compute_formula(self):
        final, lines = score.compute([])
        self.assertEqual(final, 10)
        self.assertEqual(lines, [])
        final, lines = score.compute(
            [_defect("H", "minor"), _defect("H", "minor"),
             _defect("H", "minor")]
        )
        self.assertEqual(final, 8)
        self.assertIn("(-1)", lines[0])
        self.assertIn("(-1)", lines[1])
        self.assertIn("(-0)", lines[2])
        final, _ = score.compute(
            [_defect("A", "minor"), _defect("E", "minor")]
        )
        self.assertEqual(final, 8)
        final, _ = score.compute([_defect("A", "blocking")])
        self.assertEqual(final, 5)
        final, _ = score.compute(
            [_defect("G", "blocking"), _defect("H", "minor")]
        )
        self.assertEqual(final, 4)
        final, _ = score.compute([_defect("C", "cosmetic")])
        self.assertEqual(final, 10)
        final, _ = score.compute([_defect("K", "minor")])
        self.assertEqual(final, 10)
        final, _ = score.compute([_defect("Z", "minor")])
        self.assertEqual(final, 9)

    def test_b4a_t4_parse_ok(self):
        payload = {
            "score": 9,
            "reason": "solid",
            "defects": [_defect("H", "minor")],
        }
        raw = "thinking\n\x1b[32m%s\x1b[0m\n%s" % (
            "coloured",
            json.dumps(payload),
        )
        data = score.parse(raw)
        self.assertEqual(data["score"], 9)
        self.assertEqual(data["reason"], "solid")
        self.assertEqual(len(data["defects"]), 1)

    def test_b4a_t4_parse_errors(self):
        with self.assertRaises(score.ScoreError):
            score.parse("no json here\n")
        with self.assertRaises(score.ScoreError):
            score.parse("{not json\n")
        with self.assertRaises(score.ScoreError):
            score.parse(
                json.dumps(
                    {"score": 9, "reason": "r", "defects": "nope"}
                )
                + "\n"
            )
        bad = {
            "score": 9,
            "reason": "r",
            "defects": [
                {"cat": "H", "sev": "minor", "where": "w",
                 "problem": "p"}
            ],
        }
        with self.assertRaises(score.ScoreError):
            score.parse(json.dumps(bad) + "\n")
        with self.assertRaises(score.ScoreError):
            score.parse(
                json.dumps(
                    {"score": True, "reason": "r", "defects": []}
                )
                + "\n"
            )

    def test_b4a_t5_cli_prompt(self):
        with temp_dir(prefix="pl-judge-prompt-") as root:
            doc = os.path.join(root, "doc.txt")
            src = os.path.join(root, "src.txt")
            r1 = os.path.join(root, "r1.txt")
            r2 = os.path.join(root, "r2.txt")
            out = os.path.join(root, "out.txt")
            _write(doc, "the document\n")
            _write(src, "the source\n")
            _write(r1, "R1\n")
            _write(r2, "R2\n")
            rc, out_text, _ = _run(
                ["judge", "prompt", doc, "--source", src, "--repo",
                 "/r", "--branch", "b", "--sha", "abc", "--out", out,
                 "--rules", r1, "--rules", r2]
            )
            self.assertEqual(rc, 0)
            self.assertIn("wrote %s" % out, out_text)
            with open(out, encoding="utf-8") as handle:
                built = handle.read()
            self.assertIn("R1; R2", built)
            missing = os.path.join(root, "missing.txt")
            rc, _, err_text = _run(
                ["judge", "prompt", doc, "--source", missing, "--repo",
                 "/r", "--branch", "b", "--sha", "abc", "--out", out]
            )
            self.assertEqual(rc, 2)
            self.assertIn("packleader: error:", err_text)

    def test_b4a_t6_cli_score(self):
        with temp_dir(prefix="pl-judge-score-") as root:
            ok_raw = os.path.join(root, "ok.txt")
            ok_payload = {
                "score": 9,
                "reason": "mostly fine",
                "defects": [
                    _defect("H", "minor", where="w1", problem="p1",
                            fix="f1"),
                    _defect("H", "minor", where="w2", problem="p2",
                            fix="f2"),
                ],
            }
            _write(ok_raw, "note\n" + json.dumps(ok_payload) + "\n")
            rc, out_text, _ = _run(["judge", "score", ok_raw])
            self.assertEqual(rc, 0)
            self.assertIn("model score 9 | mostly fine", out_text)
            self.assertIn("- H/minor (-1) w1: p1 => f1", out_text)
            self.assertIn("- H/minor (-1) w2: p2 => f2", out_text)
            self.assertIn("COMPUTED 8", out_text)
            self.assertIn("RESULT: ok 8", out_text)
            fail_raw = os.path.join(root, "fail.txt")
            fail_payload = {
                "score": 4,
                "reason": "invented",
                "defects": [_defect("E", "blocking")],
            }
            _write(fail_raw, json.dumps(fail_payload) + "\n")
            rc, out_text, _ = _run(["judge", "score", fail_raw])
            self.assertEqual(rc, 1)
            self.assertIn("COMPUTED 6", out_text)
            self.assertIn("RESULT: fail judge 6", out_text)
            bad_raw = os.path.join(root, "bad.txt")
            _write(bad_raw, "no json here\n")
            rc, out_text, err_text = _run(["judge", "score", bad_raw])
            self.assertEqual(rc, 2)
            self.assertIn("RESULT: fail unscorable", out_text)
            self.assertIn("packleader: error:", err_text)

    def test_b4a_t7_template_pinned(self):
        self.assertTrue(
            template.PROMPT.startswith("Score the implementation brief")
        )
        for name in ("repo_path", "branch", "sha", "server_note",
                     "source", "document", "rules"):
            self.assertEqual(
                template.PROMPT.count("{%s}" % name), 1,
                msg=name,
            )
        self.assertIn(
            "A nonexistent-citation   B wrong-member-name",
            template.PROMPT,
        )
        self.assertNotIn("CLAUDE.md / constitution", template.PROMPT)
        self.assertNotIn(".specify", template.PROMPT)


if __name__ == "__main__":
    unittest.main()
