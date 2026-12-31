# Changelog

All releases are on [PyPI](https://pypi.org/project/packleader/) and [npm](https://www.npmjs.com/package/packleader). 
Versions before 1.0 may change commands and file formats.

## 0.0.37 (2026-12-31)

- `pl round` stops before the gates, not only at the commit, when the worktree holds commits that `pl commit` did not make, and names the `git reset --soft` line that takes them back
- `pl round` says so when the output of a failed gate names a full disk, and `pl verify` flags a red run that does
- The brief check no longer reads a number after a quoted JSON key as a line of a file
- `pl guard-sleep` lets a `sleep` in a background command through, and `pl health` and `pl tokens` no longer count it as polling
- The judge prompt says at its head how many lines it has and which keys the answer needs, so a judge reads a long brief to its end and its answer can be scored
- The brief check refuses a brief whose test bullets are all guards on existing tests when it names no test file to change; before, only `pl verify` said so, after the judge and the implementer

## 0.0.36 (2026-12-31)

- `pl upgrade install --beside` installs a new version while other sessions work: each version has a folder of its own, and the `pl` command moves over only after the new version answered. The first upgrade from 0.0.35 or older still needs a quiet moment on Windows
- A job on a host whose process number now belongs to another program reads DIED and no longer RUNNING, and `pl job stop` leaves that program alone
- `pl implement --again` runs a DONE step once more, for what the implementer left out
- An implementer that reaches its usage limit after it finished counts as DONE, and one that changed no file counts as FAILED
- `pl verify` fails when a file the brief deletes is still there, and flags any other file left empty and an escape that another character replaced
- A host that gives no answer while `pl verify` reads the brief or the report is named, and is no longer taken for a missing report
- A worktree moved to a history without its base stops the round before any gate runs, with the `pl rebase` line to run
- A result says how long the machine slept during an implement or judge run
- The judge is told that HEAD is a snapshot of the named commit plus the changes on disk
- `pl commit` names the command for a gate that did not run, and a refused judge answer says which keys it left out
- The brief check no longer reads an inventory line that names several tests as one test
- While work runs, a range such as BL-12 to BL-14 under Ongoing counts for every item in it

## 0.0.35 (2026-12-30)

- Windows: the scheduled idle scan opens no window. Run `pl nag schedule install` once more after the upgrade; a task made by an older version keeps its window
- `members.M.head_test = true`: `pl verify` also runs the round's new tests on the round's own code, for members whose gates do not; `pl round` says so when a member has neither
- `pl verify` flags a line removed next to the lines the brief names
- `verify.red_timeout_s` sets how long the red run may take, and a base that does not compile counts as red when the brief says so
- A lost connection to a host no longer ends a run while its job may go on: the state is read again, and the round is refused while that job may run
- Text read from a Windows host keeps its letters outside English
- `pl judge run` says why a judge gave no judgement
- Output sent to a file shows while the command runs
- Fewer false notes: Unicode in lines a diff keeps or removes, the missing footer, and a reply without words while work runs
- The manual says when a gate must wait for its run on another machine

## 0.0.34 (2026-12-27)

- A `.cmd` or `.bat` implementer on a remote Windows host is no longer reported DIED: the host wrapper waits for it and records its exit code
- A judge or implement job is no longer timed out by time the machine slept, and a failed or stopped job says why
- A range of Do numbers, such as `Do 2-4`, covers every step inside it
- The accept refusal names the implementer report that `--accept` needs
- With the yes/no model on, an owner item that stays listed is not sent back again after more work
- With the yes/no model on, while a task or job runs and the model reads no work left, `pl nag` drops its three-things reminder
- While work runs, `pl nag` does not offer an item the reply lists under Ongoing as the next one to start, and reads "nothing else can start until ..." as waiting

## 0.0.33 (2026-12-26)

- With the yes/no model on: on Windows the key is read from the user variable when a process has none, so a background session started before the key was set reaches the model
- A send-back by the model says its score, the scale and the bar it passed
- A recorded `--red-evidence` file stands for the next verify of the same tree, so `pl round` no longer fails over a pass
- `pl policy show` says when the main checkout gives another policy than the file read
- The review step of `pl drive next` names the command that records it

## 0.0.32 (2026-12-26)

- With the yes/no model on, `pl nag` no longer sends back a closing question about a release, a delete or another owner item
- `pl nag` leaves a session to wait when it waits on running work and a question already asked of you, and its third stop check asks for one line above the footer
- `pl verify`: Flutter failures count in the red run, the output of a red run it cannot read is kept, and the evidence message says what the file must hold
- `pl verify` flags a `[REDACTED]` that the brief does not hold, and checks a briefed diff hunk by hunk
- `pl judge run` and `pl judge gate` read another member at its own ref with `--cite-member ID[@REF]`; the ref is read before a folder of the same checkout, and quoted code is no longer read as a file cite
- After `pl job stop`, a round is no longer left RUNNING
- A failed implementer says why and names its output file
- `pl guard-ask` shows a refused question when it is asked again, however much later
- Clearer messages: a refused member path, a switched-on yes/no model without a key (`pl rules show`), and a failed install that was repaired since

## 0.0.31 (2026-12-25)

- `pl upgrade install` no longer leaves the tool half-removed: it gives uv the Python the tool runs on, on Windows waits until no `pl` runs before each step, and ends with a plain `--force`. The fix applies to upgrades started by 0.0.31 and later
- A closing question the owner asked for ("let me choose", "show me options") is not sent back, and `pl guard-ask` shows the dialog then

## 0.0.30 (2026-12-25)

- `pl nag` keeps a working session going: after a stop that follows tool use it asks whether something the agent waits on can be settled, whether other work can be taken, and whether to stop at all; a reply that uses no tool is let through (`PACKLEADER_NO_KEEP_GOING=1` turns it off)
- With the model on, `pl nag` also reads whether a reply leaves work undone, and may send a reply back twice in a row although no tool was used; a question is sent back from 0.5 again
- The reply footer is titled bullet lists, what needs the owner first; a block with nothing in it is left out
- Stale lock files, caches, build output and temporary files are the session's to clear (rules block v12: run `pl rules install`)
- `pl guard-ask` refuses a dialog that mixes owner questions with others, once, naming the others
- `pl nag` sends back fewer questions that are the owner's (live systems, business records), shows each round in flight in the tracker, and names the `product.toml` that was read
- `pl nag`: the built-in question check is wrong less often; the model's log names the session and the cause of an error
- The brief gate skips fenced code, takes a partial path that fits one file, and notes Unicode escapes in code; `pl implement` says when the implementer has no shell
- `pl rebase --onto COMMIT` moves a round whose base is not in the new history
- `pl worktree add` copies submodules from a shallow checkout or a sibling worktree, and worktrees that hold submodules can be removed
- A job counts as silent only when the jobs it started and their files are silent too

## 0.0.29 (2026-12-24)

- A job gets 60 seconds to start instead of 10, so a busy machine no longer ends a gate, a build or an agent run with "job did not start"; when its process has already ended, the start fails at once and names the exit code
- `pl verify` compares the code that a brief gives (blocks of five lines or more) with the changed files and flags the lines that were copied with slips
- `pl verify` and `pl commit` name `pl rebase` when the worktree of a round was moved to a newer base, or the commits made in the worktree and how to take them back
- `pl nag` sends a question back once and then waits for the owner; the built-in check knows the project's own owner items (`[policy] extra_stop_for`); a reply that says every open item depends on the running work is not sent back
- `pl nag` counts running tasks from the end of the transcript: half a second instead of five in a very long session
- `pl wait --silent-min N` ends with exit code 3 when the output of a job has not grown for N minutes; the job goes on
- `pl judge run` prints one error line, not a Python traceback, when its job does not start; no try is used

## 0.0.28 (2026-12-24)

- `pl round` checks the report, the red evidence and the scope before it starts a gate, so a missing test name stops it at once; run again, it takes up every gate that still runs or has passed, and `gates_serial = true` under `[members.<id>]` runs the gates one after the other
- Remote hosts: a refused or dropped ssh connection is tried again, a silent host ends `pl wait` with LOST (exit code 6) and not DIED, `pl job list` and `pl status` ask each host once for at most 15 seconds, and a long PowerShell script reaches a Windows host whole
- `pl worktree add` takes submodules from the main checkout, on this machine and on a member's host, and says for each where it comes from
- `pl job stop` ends every process of a job on this machine, also when its parent has already ended
- `pl put` finds a brief in the batch folder; `pl commit` ignores the result of a gate that is no longer configured; `pl implement --accept` records work done outside `pl implement`
- `pl verify` lists the test functions that a round removed, does not count a base run without a failed test as red, does the red run for an earlier round that is not committed yet, and compares line endings as git stores them; `pl implement` rewrites CRLF files with LF (`[verify] eol = "off"` turns both off)
- `pl judge gate` and `pl judge run` take `--ref` or `--worktree DIR`; the judge history is kept once per project and the checkouts lie outside it, under `~/.packleader/judge`
- `pl judge gate` reads bold test bullets and names the test lines it skips
- `test_cmd` takes `{test_classes:FLAG}`, which puts the flag before each class
- `pl nag`: the model takes less often a question about installing a tool or an app, or about a fact only the owner knows, for one the agent could decide; the whole model call ends after 3 seconds; a task that the agent stopped itself no longer counts as running
- `pl policy show` says how a finding that was declined counts
- `pl upgrade check` ignores hooks that end within seconds; `--wait MINUTES` looks again until nothing runs
- `pl waitfor --file PATH --nonempty` waits until the file holds something

## 0.0.27 (2026-12-22)

- `pl nag` logs every yes/no model decision to `~/.packleader/nag/decisions.jsonl` (time, project, p, reason, latency, sent back or not); the file rotates at 1 MB
- `pl health --trend` adds a Nag model line per project: calls, answers, send-backs, fallbacks and p50/p95 latency

## 0.0.26 (2026-12-21)

- `pl implement --accept` keeps the work of a FAILED try once you have checked it: it needs the report and a changed file, and on a local round the changed Python files must compile; the FAILED output and the round refusal name it
- `pl commit` and the tree check work when the project's git ignore rules list `.radarhound`
- `pl plan new` writes the Do item limit (`[judge] max_items`, default 5) into the brief skeleton; the manual documents `max_items`
- `pl upgrade install` retries with `--force`, which rebuilds a half-removed tool env, and prints the recover command when it still fails
- `pl nag` sees task notices that arrive mid-turn, so it no longer says a finished task is still running
- `pl guard-sleep` does not count a `sleep` inside a heredoc or a PowerShell here-string, unless the heredoc feeds a shell
- A remote round's commit retries the scp copy of the message once
- `pl judge run` does not read cites inside fenced code
- `pl rules check` prints the found and current rules versions, whether the SessionStart hook delivers the rules, and "not a product folder" outside a product

## 0.0.25 (2026-12-19)

- `pl nag` can ask Google's gemini-decision-2 whether a reply asks the owner something the agent could decide; opt in with `[nag] model = "gemini"` in product.toml or `PACKLEADER_NAG_MODEL=gemini`, with a key in `GEMINI_API_KEY`. E-mails and `nag.scrub_file` words are blanked out before the call; without a key, on a timeout or any error the built-in check decides. Off by default
- `pl health` warns when `nag.model` is gemini but `GEMINI_API_KEY` does not reach the session (restart Claude Code after setting it)
- `pl upgrade install` retries a failed install once with `--no-cache`; `pl upgrade check` reports a failed hand-off and its log
- `pl judge run` says where it read the cites on a cite failure and records the brief's git tree in the judge history

## 0.0.24 (2026-12-19)

- `/pl-drive` slash command and rules v11: the session runs the step `pl drive next` names and drives every open card at once
- `pl drive next` takes several batch folders and names the next step of every open member; background steps are marked so they start together
- `pl drive judge --from FILE` and `pl drive review --from FILE` read the judge's or the review's result from its output; the review is recorded on the round
- `pl waitfor --probe memory:MB|disk:MB:PATH|network:HOST:PORT` waits until there is enough free memory or disk, or a host answers
- `pl health --trend` shows per day: sessions, last replies without the footer, last replies that ask for a go, and long sleeps
- `pl nag` sends back a reply whose Left: line hands a machine block (memory, disk, network) to the owner, and names the fixed sentence and the probe to start instead
- `pl drive blocked BATCH --kind memory|disk|network` marks a card blocked by the machine; `pl drive next` then names a background wait until the probe passes and resumes by itself
- `pl upgrade` waits until no `pl` runs anywhere
- macOS tests run outside the release gate

## 0.0.23 (2026-12-19)

- `pl drive next`, `stop`, `resume`, `judge`, `review` and `log`: code picks a card's next step and decides when the judge and review loops end
- The judge loop has no cap: after 3 tries with no pass, the first try that beats every earlier score is accepted; a stall is noted, not stopped
- `pl policy` has no review-round cap unless you set one, and no stop for a low judge score after 3 tries
- `pl nag` reads the policy, blocks replies that ask for a go the policy already gives, and asks for the Done/Ongoing/Left footer
- `policy.auto_push_when_clean` setting
- `pl config show`, `get` and `set`, and the `/pl-config` command
- `pl commit` and `pl round` take `--push`; a `[commit]` trailer is added from product.toml
- `pl judge gate` and `pl judge cites` take `--cite-root DIR`, as `pl judge run` does; without `--root` they read cites from the git top-level
- The judge gate flags an untracked cite file, a Do list that changes only tests, and names the line of an open question
- `pl judge run` removes checkouts no run used for a day, fetches a missing ref, and works from a linked worktree
- `pl verify` handles CRLF base files, test-only rounds, a member's busy exit code, and Node packages in the red run
- `pl implement` fails a DONE run whose Python does not compile, and stops a run whose model turns keep failing
- `pl put` explains an edited brief and a run from inside a worktree
- `pl worktree add` fetches the base's remote first on a remote host; ssh connections are retried

## 0.0.22 (2026-12-17)

- `pl gate` refuses while a listed process runs on the host
- Gate and verify jobs are judged by their exit code
- Say that --root must be the project root
- `pl rebase` re-records a round's base after a worktree rebase
- Parallel by default (rules v9, nag nudges while work runs)
- The canary's stop check waits for a quick agent in a window
- `pl worktree add` and `pl put` work on a remote Windows host
- A README that shows the tool working, plus a manual and this changelog
- `pl init` writes a config a round accepts; `pl config check` names the gaps
- `pl verify` names the fix for its first-run failures
- `pl judge run` says why the computed score differs and names its job at the start
- A stopped job never reads as DONE
- Release notes come from this changelog
- A remote Windows host reports a cmdlet's result
- Each `pl judge run` reads its own prompt file
- The judge reads the member's own repository or refuses
- A failed `pl implement` round lists what it left and can be tried again
- `pl verify` flags a change outside the brief's scope
- `pl` reads and writes UTF-8 on every console
- Rules v10: decide and go on instead of asking at every step; the Stop hook sends back a question that is not for the owner
- A hook refuses the first ask-the-user dialog that is not about an owner item (`pl guard-ask`)
- Only a judgement uses a judge try, and each document has its own tries
- `pl gate`, `pl verify`, `pl commit` and `pl rebase` refuse a round whose implement failed or still runs, by name
- `pl implement` retries a round whose implement job ended without recording a result
- A Windows file replace that is refused for a moment is retried (round state, hook registration)
- Two `pl judge run` calls at one commit take turns making the checkout
- The brief gate accepts a grep written as rg or hits, a bulleted No test note, and cites in backticks or in a comma list
- `pl worktree add` on a remote host names what a failed later step left behind and keeps the ssh error
- `pl put` accepts a small edit of a judged brief (`[judge] edit_lines`)
- A remote command's exit marker no longer shows as an error; `pl config check` warns about a double quote in a Windows-host gate
- `pl judge gate` and `pl judge cites` take `--member`; cites know more file types; "ambiguous" and "not found" are separate messages
- `pl verify`, `pl commit` and the tree check ignore an untracked `.radarhound/` folder
- `pl job list` shows every job with its state, start time and directory; `pl put` names the judge folder it searched
- `pl judge run` notes that a cite in another member's repository needs that member's judge_path; `pl config check` names a remote member without it
- `pl worktree add` initialises the submodules of a new local worktree
- The `batch_dir` help of `pl put`, `pl implement`, `pl gate`, `pl verify`, `pl commit`, `pl rebase` and `pl round` names the audit folder `pl plan new` made
- `pl health` does not report a rule line that says the opposite ("never poll with sleep")
- `pl round` prints where the verify result lives (`<batch>/state.json`)
- `pl gate` waits for a busy host when `busy_wait` is set
- `pl status` lists older rounds under "Older rounds"
- `pl worktree add` prints the numbered batch folder of its slug
- `pl health` lists the sleep calls it counts and groups its findings
- `pl waitfor --pid` says when the process was already gone
- `pl judge cites`: a number glued to a word is not a cite
- `pl left` lists every batch and round still open
- `pl commit` accepts a gate whose tree differs only in line endings
- `pl judge run --cite-root DIR` resolves cites in another member's checkout
- The manual names the gate shell on every host and says to skip `pl init` when `product.toml` exists
- `pl verify` and `pl round` take `--red-evidence FILE` for tests that run outside `test_cmd`
- `pl worktree add` initialises submodules on a member's host too

## 0.0.21 (2026-12-15)

- `pl status` marks a silent host job as stalled

## 0.0.20 (2026-12-14)

- Opt-in auto install of Packleader and rules updates from the Stop-hook offer
- `pl health`, a read-only check of rules, hooks, CLAUDE.md conflicts and recent sessions
- /pl-health and /pl-fix slash commands via pl health --install-commands, plus two health fixes

## 0.0.19 (2026-12-14)

- The Stop hook offers a new pl version and a refreshed rules block
- Fix test cleanup helper on macOS: keep owner rwx and ignore TypeError from os.open

## 0.0.18 (2026-12-13)

- `pl waitfor`: block until a process exits or a file appears
- Rules v8: wait with pl waitfor for anything that is not a pl job
## 0.0.17 (2026-12-13)

- Status, nag: see a stalled job
- Nag scan: a project with only stalled jobs counts as idle
## 0.0.16 (2026-12-13)

- `pl worktree` and pl put for a member on a remote host
- `pl implement` runs the agent on a remote member's host
- `pl gate` runs a remote round's gates on the member's host
- `pl verify` checks a remote round on the member's host
- Rules block v7 and nag text: never idle on a job, never wait on a notice alone
- `pl commit` commits a remote round on the member's host
- Policy: auto-merge when clean as a user-level default
## 0.0.15 (2026-12-12)

- Add judge run --parent and stale-child check in split-check
- Add a plan size gate to the pre-judge gate
- Confine the ro form of the claude agent template
- `pl nag` scan and pl nag schedule

## 0.0.14 (2026-12-11)

- Gate: short failure report, known failures and flaky retry in pl round
- Remote: stop kills the whole process tree on hosts without setsid; CI fail-fast off
- Canary: kill leftover processes of finished jobs on cleanup
- Verify: kill the whole process tree when red-on-base times out
- Commit: refuse when the tree changed after verify or a gate
- Gate: placeholders {branch} {worktree} {base_sha} and a per-gate cwd
- Verify: {test_classes} placeholder in test_cmd
- Add judge.gate_modules: project gate rule modules
- Plan: split-check command for parent and child plans
- Add [policy] config table and pl policy show
- Rules block v6: follow the project merge policy
- Add policy.verdict and pl policy verdict
## 0.0.13 (2026-12-11)

- `pl nag` stays quiet while background tasks run; lists by priority
- Tests: canary leak check compares against a snapshot
- Tokens: label a transcript by its first cwd
- Jobs: `pl job start --expect <path>`
- Jobs: `pl watch`/`pl wait` report STOPPED after `pl job stop`
- Rules: drop the per-item /compact rule from the rules block, v5
- Release: 0.0.13

## 0.0.12 (2026-12-10)

- Jobs and locks detect pid reuse; runner writes its own .pid
- Stale lock and guard takeover by rename (atomic steal)
- Watch freshness from the filesystem clock; absolute activity globs
- Runner script-path check, Windows timeout fallback, cmd-unsafe batch argv, host start cleanup
- `pl guard-sleep` PreToolUse hook refuses long sleep polling
- Push pl round (tip line on single steps, rules block v4)
- `pl tokens` reports per-day, per-project token use from transcripts
- Release: 0.0.12

## 0.0.11 (2026-12-10)

- --poll must be a finite number > 0
- Member path and remote must not be empty strings
- Role model and effort must not be empty strings
- Banner measures its own stream; FORCE_COLOR honoured
- BL-15, BL-16, BL-17: tests for the hook installer and the CI workflow layout
- Privacy and stdlib check hardening
- Release: 0.0.11

## 0.0.10 (2026-12-09)

- `pl job` start --host runs jobs on Linux and macOS hosts over ssh
- B5b-1: gate keys in the pack and pl gate runs a member's gates detached
- The shipped claude implementer template can run shell commands
- B5b-2: pl verify checks a round's diff against its base
- B5b-3: red-on-base inside pl verify
- B5b-4: pl commit
- Token rules in the Packleader rules block (v3)
- `pl round`
- Release: 0.0.10

## 0.0.9 (2026-12-09)

- Canary review findings
- BL-30c-1: pl upgrade check
- B6a-2d: --host-dir for host jobs
- B6a-2d: BL-36 test fakes accept host_dir
- `pl status`
- Ongoing line shows the job detail
- `pl nag` Stop hook points idle sessions at the backlog
- Stop hook command fails open when pl lacks nag
- BL-30c-2: pl upgrade install with a safe hand-off on Windows
- `pl judge` prompt and pl judge score (minors capped at 2)
- `pl judge` gate and pl judge cites
- Open-question pattern needs a space after 'if none'
- `pl judge` run with pinned read, try counter and history
- `pl plan` new creates the audit folder skeleton
- A finished rc=0 job is judged by its output tail; FAILED names the match
- `pl init` writes a valid product pack in one command
- Canary check 7 runs a real shell command inside the agent
- Only an installed release registers Claude Code hooks
- `pl wait` takes several job ids
- BL-46, BL-48: gate phrases may wrap lines; BL-28 T6 test no longer leaks a temp dir
- `pl init` quotes a root holding a space or shell character in its next hint
- B5a-2: pipeline state.json and the generated tracker block for a batch
- B5a-1: pl worktree add|list|remove for a local member
- B5a-3: pl put places a judged brief in a member worktree and opens a round
- B5a-4: pl implement runs the implementer role detached, with fallback
- Release: 0.0.9
- Test: start_handoff expects the Windows no-window flag on every OS

## 0.0.8 (2026-12-08)

- B6a-2a: one ssh connection per remote step (-EncodedCommand)
- B6a-2b: watch rides out short ssh drops for host jobs
- B6a-2c: cmd metacharacters in host job commands
- `pl agent` list shows where an agent is; remote agents
- No console windows on Windows; remote state race
- Release: 0.0.8

## 0.0.7 (2026-12-08)

- B6a-1a: ssh/scp transport to a Windows host (remote_win)
- B6a-1b: pl job start --host (Windows host over ssh)
- Release: 0.0.7

## 0.0.6 (2026-12-07)

- Feat(rules): field-notes paths per machine from PACKLEADER_PL_NOTES / PACKLEADER_RH_NOTES
- Release: 0.0.6

## 0.0.5 (2026-12-07)

- Feat(rules): pl registers a SessionStart hook so every Claude Code session loads the rules; upgrade rule
- Release: 0.0.5

## 0.0.4 (2026-12-07)

- Npm: launcher package that runs the PyPI release; release job publishes it
- Feat(rules): pl rules show/install/check writes the working rules block into CLAUDE.md
- Fix(jobs): PATH-order exe on Windows, failure tail in wait/watch, self-ignoring jobs dir, setup hint
- Release: 0.0.4

## 0.0.3 (2026-12-07)

- Fix(agents): rooted prompt paths are absolute on Python 3.13 Windows too
- Release: 0.0.3

## 0.0.2 (2026-12-07)

- Feat(b3a): agent templates, shipped agents, fixed prompts, pl agent
- Fix(b3a): refuse cmd.exe-parsed arguments, check custom templates, pl agent reads the project
- Feat(b3b): agent canary 1-6, run-and-wait with timeout kill, exe on the job PATH
- Feat(b3c): role runs fall back to the next agent on limit output
- Fix(b3c): canary review findings and sandbox cleanup
- Test: one retrying temp-dir helper for tests that start jobs; Attempt.job_id
- Fix(b3c): fallback review findings (classify window, exit 0 check, errors kept)
- Release: 0.0.2

## 0.0.1 (2026-12-05)

- Chore: start Packleader (license, readme, git settings)
- Feat(b1): package skeleton, banner, product pack config, product model, CLI
- Feat(b1b): privacy check, git hooks, CI matrix, installed-release check
- B1b round 3: privacy and stdlib gates fail closed on encodings and missing input
- Feat(b2): local runner, detached jobs, watch events, host locks
- Fix(b2): jobs run in the project, failures exit non-zero, lock and id races closed
- Ci: release workflow publishing to PyPI through trusted publishing
