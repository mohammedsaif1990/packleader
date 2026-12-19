# Packleader

**Your AI agent says "done". Packleader says "prove it".**

Packleader is a delivery pipeline for [Claude Code](https://claude.com/claude-code). A second model
judges every plan before any code is written. The agent works in its own git worktree. Your own
test commands prove the change, and nothing is committed until they pass.

[![PyPI](https://img.shields.io/pypi/v/packleader)](https://pypi.org/project/packleader/)
[![npm](https://img.shields.io/npm/v/packleader)](https://www.npmjs.com/package/packleader)
[![CI](https://github.com/mohammedsaif1990/packleader/actions/workflows/ci.yml/badge.svg)](https://github.com/mohammedsaif1990/packleader/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://github.com/mohammedsaif1990/packleader/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/mohammedsaif1990/packleader/blob/main/LICENSE)

![You ask Claude Code for a change and it drives Packleader](https://raw.githubusercontent.com/mohammedsaif1990/packleader/main/docs/assets/demo-chat.gif)

<sub>A real Claude Code session on a toy repository. One sentence from the user; the agent makes the
worktree, writes the brief, gets it judged, has the change written, and runs the gates, all by
calling `pl`. Reads and blocked calls are not drawn, and the status footers in the middle are cut
to their first paragraph. Nothing is added. See
[docs/demo.md](https://github.com/mohammedsaif1990/packleader/blob/main/docs/demo.md).</sub>

You talk to the agent and it runs `pl` for you. The commands it runs look like this:

![One Packleader round in a terminal](https://raw.githubusercontent.com/mohammedsaif1990/packleader/main/docs/assets/demo.gif)

<sub>The real output of one round on a toy repository, typed in a terminal. Only the waiting is cut.
The full record, with the three errors of our first attempt, is in
[docs/demo.md](https://github.com/mohammedsaif1990/packleader/blob/main/docs/demo.md).</sub>

## Quickstart

You need Python 3.12 or newer, git and Claude Code.

```sh
uv tool install packleader          # or: pipx install packleader
cd your-repo
pl init --product shop --member app:implementer
pl rules install --root .
```

Add your test commands and the implementer agent to `.packleader/product.toml`:

```toml
[members.app]
role = "implementer"
base = "main"
gates = { test = "python -m unittest discover -s tests" }
test_cmd = "python -m unittest {tests}"

[roles.implementer]
agent = "claude"
```

On Windows, also run `git config core.autocrlf false` in the repository
([why](https://github.com/mohammedsaif1990/packleader/blob/main/docs/manual.md#set-up-a-project)).

Then ask Claude Code for a change as you always do. The rules that `pl rules install` wrote into
`CLAUDE.md` tell it to plan, get the plan judged, implement in a worktree and prove the result
with `pl`. The [manual](https://github.com/mohammedsaif1990/packleader/blob/main/docs/manual.md)
shows each step.

On its first run, `pl` adds its hooks to `~/.claude/settings.json`: one loads the rules when a
session starts, one points an idle session at the open backlog, one refuses long `sleep` polling,
and (since 0.0.22) one refuses once a question that is not the owner's to decide.
Set `PACKLEADER_NO_HOOK=1` to opt out.

## What changes

| | One agent session on its own | With Packleader |
|---|---|---|
| Who checks the plan | The model that wrote it | A second model, against your request and the real code. Pass mark 8 of 10, at least 3 tries, then the first try that beats every earlier score |
| Code the plan cites | Taken on trust | A program resolves every `file:line` cite before the judge is called |
| Who runs the tests | The agent, and you trust its report | `pl gate` runs your commands and reads the exit code |
| Do the new tests test the change? | Unknown | The new tests must fail on the base commit (the "red run") |
| Where the agent edits | Your checkout | One git worktree per task |
| What stops a commit | Nothing | `pl put` refuses a brief the judge did not pass; `pl commit` refuses a round that is not gated and verified |
| What stops a merge or a deploy | Your attention | A policy the session reads before every merge. Deploys and database changes always stop for you |
| A 15-minute build | The session waits, or polls | A background job wakes the session, which starts the next task meanwhile |
| The record | Chat scrollback | One audit folder per task: plan, brief, scores, reports, gate output |
| Cost | Lower | Higher: a judge call per brief and a full gate per round |

Packleader is not a replacement for Claude Code. It is a command line tool, `pl`, that a Claude
Code session drives. It calls no model API itself and uses only the Python standard library.

## A real verdict

This is the judge on a brief for a change to Packleader itself (cleanup of leftover processes),
shortened at the `[...]` marks. The brief looked complete, and every cite was correct:

```text
model score 5 | Citations hold, but the POSIX path misses zombie wrappers (T1 and real canary
runs fail), and the D1 step 1 claim that _read_json raises on a missing job is false.
- J/blocking (-2) D1 step 3 (pid_matches) / T1 / jobs.py:408, 465-483: The wrapper is a child of
  the canary or test process that Popen'd it, and nothing reaps it. The dead wrapper stays a
  zombie, pid_alive's os.kill(pid, 0) succeeds, and pid_matches stays True. kill_leftovers then
  returns False at step 3, so T1 fails and the canary cleanup kills nothing. [...]
  => On POSIX, call os.waitpid(pid, os.WNOHANG) (ignore ChildProcessError) before the pid_matches
  check in step 3. [...]
- F/minor (-2) D1 step 1: The text says a missing job raises JobError inside _read_json. It does
  not: _read_json (jobs.py:350-355) returns {} on OSError or ValueError [...]
COMPUTED 6
RESULT: fail judge 6
```

The fix was a change to the text of the brief. The second try scored 9, and the change shipped in
0.0.14. Without the judge, the same defect would have cost an implementation run and a failed
test run on Linux before anyone saw it. More examples, and what the judge gets wrong, are in
[How we use it](https://github.com/mohammedsaif1990/packleader/blob/main/docs/how-we-use-it.md).

## How it works

```
 plan ──► judge ──► brief ──► judge ──► worktree ──► implement ──► gate ──► verify ──► commit
 brain    2nd model  brain    2nd model  pl           your agent    your     pl         pl
                                                                    tests
```

The "brain" is your Claude Code session. The implementer is the agent CLI you choose: `claude`
and `muse` are stable, `codex`, `opencode` and `agy` are experimental. A member repository can
live on another machine, and then the jobs, the gates and git run there over ssh.

## Status and limits

**Alpha (0.0.x).** We use it every day on five projects, but commands and file formats still
change between releases.

- It is not an agent. Without Claude Code as the brain and one agent CLI, it does nothing.
- It does not make a weak model write good code. It makes a bad result visible earlier.
- The judge is a model. A score of 8 means "no problem found", not "correct".
- The merge policy is read by the session, not enforced by a program. `pl` itself never opens or
  merges a pull request.
- Setup has rough edges. `pl init` does not yet write everything a round needs, and some error
  messages do not say how to fix the cause. The manual lists what to add.
- One developer has run it so far. Linux and macOS pass CI, but daily use is on Windows with one
  remote build host.

## Documentation

- [Manual](https://github.com/mohammedsaif1990/packleader/blob/main/docs/manual.md): install, set
  up a project, run a task, background jobs, the policy, every command and config key
- [How we use it](https://github.com/mohammedsaif1990/packleader/blob/main/docs/how-we-use-it.md):
  figures and examples from our own use, what it changed, what still hurts
- [Demo transcript](https://github.com/mohammedsaif1990/packleader/blob/main/docs/demo.md)
- [Changelog](https://github.com/mohammedsaif1990/packleader/blob/main/CHANGELOG.md)
- [Contributing](https://github.com/mohammedsaif1990/packleader/blob/main/CONTRIBUTING.md)

## License

MIT. See [LICENSE](https://github.com/mohammedsaif1990/packleader/blob/main/LICENSE).
