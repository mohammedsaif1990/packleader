"""Agent templates, shipped agents and run_agent (B3a, tests T1-T4, T6)."""

import os
import tempfile
import unittest
from unittest import mock

from packleader.agents import shipped, template


def _basic_tpl(**overrides):
    fields = {
        "name": "t",
        "rw": (
            "x",
            "--model",
            "{model}",
            "--effort",
            "{effort}",
            "--dir={workdir}",
            "{prompt}",
        ),
        "ro": None,
        "model": "m1",
        "effort": "",
        "env": (),
        "status": "stable",
        "fallback_patterns": (),
        "timeout_s": 60,
    }
    fields.update(overrides)
    return template.AgentTemplate(**fields)


class B3aT1RenderTest(unittest.TestCase):
    def test_b3a_t1_render_argv(self):
        tpl = _basic_tpl()
        with mock.patch.object(template.shutil, "which", return_value="<which>"):
            argv = template.render(tpl, "rw", workdir="/w", prompt="go")
        self.assertEqual(argv, ["<which>", "--model", "m1", "--dir=/w", "go"])
        with self.assertRaises(template.AgentError) as raised:
            template.render(tpl, "xx", workdir="/w", prompt="go")
        self.assertIn("form must be rw or ro", str(raised.exception))
        bad = _basic_tpl(rw=("x", "{bogus}"))
        with mock.patch.object(template.shutil, "which", return_value="<which>"):
            with self.assertRaises(template.AgentError) as raised:
                template.render(bad, "rw", workdir="/w", prompt="go")
        self.assertIn("unknown placeholder {bogus}", str(raised.exception))
        with mock.patch.object(template.shutil, "which", return_value=None):
            with self.assertRaises(template.AgentError) as raised:
                template.render(tpl, "rw", workdir="/w", prompt="go")
        self.assertIn("not found on PATH", str(raised.exception))
        with self.assertRaises(template.AgentError) as raised:
            template.render(tpl, "ro", workdir="/w", prompt="go", resolve_exe=False)
        self.assertIn("has no read-only form", str(raised.exception))
        literal = _basic_tpl(rw=("x", "--setting-sources", "", "{prompt}"))
        argv = template.render(
            literal, "rw", workdir="/w", prompt="go", resolve_exe=False
        )
        self.assertEqual(argv, ["x", "--setting-sources", "", "go"])
        with tempfile.TemporaryDirectory(prefix="pl-test-b3a-t1-") as work:
            task = os.path.join(work, ".packleader", "run", "t.md")
            task_tpl = _basic_tpl(rw=("x", "{task_rel}", "{prompt}"))
            argv = template.render(
                task_tpl,
                "rw",
                workdir=work,
                prompt="go",
                task_file=task,
                resolve_exe=False,
            )
            self.assertEqual(argv, ["x", ".packleader/run/t.md", "go"])
            with tempfile.TemporaryDirectory(prefix="pl-test-b3a-t1o-") as other:
                outside = os.path.join(other, "t.md")
                with self.assertRaises(template.AgentError) as raised:
                    template.render(
                        task_tpl,
                        "rw",
                        workdir=work,
                        prompt="go",
                        task_file=outside,
                        resolve_exe=False,
                    )
                self.assertIn(
                    "task file must be under workdir", str(raised.exception)
                )


class B3aT2PromptsTest(unittest.TestCase):
    def test_b3a_t2_prompts_and_env(self):
        self.assertEqual(
            template.implementer_prompt(
                ".packleader/run/b.md", ".packleader/run/r.md"
            ),
            template.IMPLEMENTER_PROMPT.format(
                brief_rel=".packleader/run/b.md",
                report_rel=".packleader/run/r.md",
            ),
        )
        self.assertIn("Never run a build", template.IMPLEMENTER_PROMPT)
        for bad in ("../x.md", "C:/x.md", "/x.md", ""):
            with self.assertRaises(template.AgentError) as raised:
                template.implementer_prompt(bad, "r.md")
            self.assertIn("relative to the worktree", str(raised.exception))
            with self.assertRaises(template.AgentError):
                template.implementer_prompt("b.md", bad)
            with self.assertRaises(template.AgentError):
                template.inventory_prompt(bad, "r.md")
        self.assertIn(
            "Cite every fact as path:line.",
            template.inventory_prompt("t.md", "r.md"),
        )
        env_tpl = _basic_tpl(env=(("A", "{workdir}/x"),))
        self.assertEqual(
            template.render_env(env_tpl, workdir="/w"), {"A": "/w/x"}
        )
        with self.assertRaises(template.AgentError) as raised:
            template.render(
                _basic_tpl(), "rw", workdir="/w", prompt="", resolve_exe=False
            )
        self.assertIn("empty prompt", str(raised.exception))
        prompt_tpl = _basic_tpl(rw=("x", "{prompt}"))
        argv = template.render(
            prompt_tpl,
            "rw",
            workdir="/w",
            prompt="say {x} now",
            resolve_exe=False,
        )
        self.assertEqual(argv, ["x", "say {x} now"])


class B3aT3ShippedTest(unittest.TestCase):
    def test_b3a_t3_shipped_agents(self):
        self.assertEqual(shipped.SHIPPED["claude"].status, "stable")
        self.assertEqual(shipped.SHIPPED["muse"].status, "stable")
        for name in ("opencode", "codex", "agy"):
            self.assertEqual(shipped.SHIPPED[name].status, "experimental")
        self.assertEqual(
            shipped.SHIPPED["muse"].ro[-2:], ("--disable-shell", "{prompt}")
        )
        claude_rw = shipped.SHIPPED["claude"].rw
        self.assertIn("--setting-sources", claude_rw)
        self.assertEqual(
            claude_rw[claude_rw.index("--setting-sources") + 1], ""
        )
        self.assertIsNone(shipped.SHIPPED["opencode"].ro)
        for item in shipped.SHIPPED.values():
            self.assertEqual(
                item.fallback_patterns, shipped.DEFAULT_FALLBACK_PATTERNS
            )
            self.assertEqual(item.timeout_s, 3600)
        with mock.patch.object(template.shutil, "which", return_value="<which>"):
            argv = template.render(
                shipped.SHIPPED["muse"], "rw", workdir="/w", prompt="go"
            )
        self.assertIn("--model", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "muse-spark-1.3")
        self.assertNotIn("--reasoning-effort", argv)


class B3aT4RunAgentTest(unittest.TestCase):
    def test_b3a_t4_run_agent_starts_job(self):
        tpl = _basic_tpl(env=(("A", "{workdir}/a"),))
        with mock.patch.object(template.shutil, "which", return_value="<which>"):
            with mock.patch.object(
                template.jobs, "start", return_value="job1"
            ) as started:
                job_id = template.run_agent(
                    "root", tpl, "rw", workdir="/w", prompt="go", tag="tag1"
                )
        self.assertEqual(job_id, "job1")
        args, kwargs = started.call_args
        self.assertEqual(
            list(args), ["root", ["<which>", "--model", "m1", "--dir=/w", "go"]]
        )
        self.assertEqual(
            kwargs, {"cwd": "/w", "tag": "tag1", "env": {"A": "/w/a"}}
        )


class B3aT9RenderTest(unittest.TestCase):
    def test_b3a_t9_single_pass_workdir_and_cmd_refusal(self):
        with tempfile.TemporaryDirectory(prefix="pl-test-b3a-t9-") as work:
            task = os.path.join(work, "t.md")
            tpl = _basic_tpl(rw=("x", "{prompt}"))
            argv = template.render(
                tpl,
                "rw",
                workdir=work,
                prompt="explain {task_rel}",
                task_file=task,
                resolve_exe=False,
            )
            self.assertEqual(argv, ["x", "explain {task_rel}"])
        tpl = _basic_tpl(rw=("x", "{workdir}"))
        argv = template.render(
            tpl, "rw", workdir="sub", prompt="go", resolve_exe=False
        )
        self.assertEqual(argv, ["x", os.path.abspath("sub")])
        cmd_tpl = _basic_tpl(rw=("claude", "{prompt}"))
        with mock.patch.object(
            template.shutil, "which", return_value="C:\\x\\claude.CMD"
        ):
            with self.assertRaises(template.AgentError) as raised:
                template.render(
                    cmd_tpl, "rw", workdir="/w", prompt='fix it" & calc'
                )
            self.assertIn("cmd.exe would parse", str(raised.exception))
            with self.assertRaises(template.AgentError) as raised:
                template.render(cmd_tpl, "rw", workdir="/w", prompt="100%")
            self.assertIn("cmd.exe would parse", str(raised.exception))
            argv = template.render(
                cmd_tpl,
                "rw",
                workdir="/w",
                prompt=template.implementer_prompt(
                    ".packleader/run/b.md", ".packleader/run/r.md"
                ),
            )
            self.assertEqual(argv[0], "C:\\x\\claude.CMD")
        with mock.patch.object(
            template.shutil, "which", return_value="/usr/bin/claude"
        ):
            argv = template.render(
                cmd_tpl, "rw", workdir="/w", prompt='fix it" & calc'
            )
            self.assertIn('fix it" & calc', argv)


class B3aT10RunAgentCwdTest(unittest.TestCase):
    def test_b3a_t10_run_agent_uses_absolute_workdir(self):
        tpl = _basic_tpl(env=(("W", "{workdir}"),))
        with mock.patch.object(
            template.shutil, "which", return_value="<which>"
        ):
            with mock.patch.object(
                template.jobs, "start", return_value="job1"
            ) as started:
                job_id = template.run_agent(
                    "root", tpl, "rw", workdir="sub", prompt="go"
                )
        self.assertEqual(job_id, "job1")
        _args, kwargs = started.call_args
        self.assertEqual(kwargs["cwd"], os.path.abspath("sub"))
        self.assertEqual(kwargs["env"], {"W": os.path.abspath("sub")})


class B3aT12CodexRoTest(unittest.TestCase):
    def test_b3a_t12_codex_ro(self):
        self.assertIsNone(shipped.SHIPPED["codex"].ro)


class B3aT6ResolveTest(unittest.TestCase):
    def test_b3a_t6_resolve_override(self):
        tpl = template.resolve("muse", {"agents": {"muse": {"model": "m2"}}})
        self.assertEqual(tpl.model, "m2")
        self.assertEqual(tpl.rw, shipped.SHIPPED["muse"].rw)
        self.assertEqual(tpl.status, "experimental")
        self.assertIs(template.resolve("muse", {}), shipped.SHIPPED["muse"])
        with self.assertRaises(template.AgentError) as raised:
            template.resolve("ghost", {})
        self.assertIn("unknown agent ghost", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
