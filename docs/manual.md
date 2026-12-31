# Packleader manual

This manual covers installing `pl`, setting up a project, running one task, background jobs, the
merge policy, and every command and config key. Every command also has `--help`.

- [Install](#install)
- [Set up a project](#set-up-a-project)
- [Run one task](#run-one-task)
- [Long work](#long-work)
- [Policy](#policy)
- [Command reference](#command-reference)
- [Config reference](#config-reference)
- [Environment variables](#environment-variables)
- [Tools around it](#tools-around-it)

## Install

You need Python 3.12 or newer and git. Pick one:

```sh
uv tool install packleader        # recommended
pipx install packleader
pip install packleader
npx packleader --version          # no install: the npm launcher runs it through uvx or pipx
```

Check it:

```sh
pl --version
pl agent list                     # which agent CLIs were found
```

On its first run, an installed `pl` adds four hooks (three in 0.0.21) to `~/.claude/settings.json`
and prints one line for each:

| Hook | Command | What it does |
|------|---------|--------------|
| SessionStart | loads the rules | A new Claude Code session starts with the Packleader rules |
| Stop | `pl nag` | An idle session is pointed at the open backlog, or at parallel work while a job runs. While a session keeps working it is kept going: at each stop after a tool was used since the later of the last send-back and the owner's last message, it is asked three things (can you settle what you wait on the owner for, is there other work, should you really stop); a reply that uses no tool is let through. With the model on (below) the same call also asks whether the reply leaves work the writer could start now; it is asked in three wordings, and at an average of 0.2 or more it is sent back to do it, in a line that gives the score and the bar it passed, and the model may send a reply back up to twice in a row although no tool was used. A session waits when its footer has an Ongoing block, a Left (needs you) block and no other Left block, and a background task of it runs: it is then not sent back for work left, nor asked the three things when no backlog item is open, and the model's reading of a question counts only when the built-in check also finds a question that is not the owner's. While a background task or job runs and the model reads no work left, a session is also not asked the three things, and the reminder about open items goes out without them, at most twice for the same list. A reply that says nothing else can start until running work ends counts as one that says every open item waits. While work runs, an open item whose id the reply lists under Ongoing (also inside a range such as BL-12 to BL-14, or a list such as BL-12/13) is not offered as the next one to start. In every case the model's reading of a question is dropped when a line that asks names an owner item, as the built-in check reads it (a release, a delete, an item of extra_stop_for); a push or a merge that an auto policy allows is not one. This needs a Packleader project (a backlog or `.packleader/product.toml`) and an interactive session (never `claude -p`); PACKLEADER_NO_KEEP_GOING=1 turns it off. A reply that ends on a question to the owner is sent back once, to decide and go on, unless the question is about an owner item such as a push or a delete (needs a Claude Code version that gives the Stop hook the reply text) or an item of `[policy] extra_stop_for`. A closing question is let through when the owner's last message asked to be offered the choice ("let me choose", "show me options"), and `pl guard-ask` shows the dialog then. After a question was sent back, a reply that asks nothing new is let through until the owner writes again; this also holds after more work for a reply whose only ask is Left (needs you) lines an earlier reply already held. Under an auto policy (policy.auto_merge_when_clean or policy.auto_push_when_clean true) a closing question about a merge or a push is not the owner's, so it is sent back too. With nag.model = "gemini" (or PACKLEADER_NAG_MODEL=gemini) and a key in GEMINI_API_KEY, Google's gemini-decision-2 reads the reply's last 2000 characters and decides whether it asks the owner something the agent can decide (threshold 0.5, given with the score in the send-back line; at most 3 seconds for the whole call); without a key, on a timeout or an error the built-in check above decides. E-mail addresses and the words in nag.scrub_file are blanked out first; Google's Gemini API terms say text sent on the free tier may be used to improve Google's products; check the terms for your key's tier. Each decision is logged to ~/.packleader/nag/decisions.jsonl (time, project folder, session id, p, why the built-in check took over, the HTTP status or exception type of an error, latency, sent back or not; never the reply text); pl health --trend sums it up. A reply without a footer is sent back once: no line starts with Done:, Ongoing: or Left: (a remark in brackets may stand before the colon, as in **Left (needs you):**; a block with nothing in it is left out; a reply without a word, such as "-", needs no footer); PACKLEADER_NO_FOOTER=1 turns that off. A line of a Left block that hands a machine block to the owner (low memory, a full disk, an unreachable server: "tell me when", "let me know when", "check the connection") is sent back with the fixed sentence for the kind and the probe to start; PACKLEADER_NO_BLOCK_CHECK=1 turns that off. A reply without a word, such as the "-" that answers a check, stands while work runs. |
| PreToolUse | `pl guard-sleep` | A `sleep` of 60 seconds or more in a shell command is refused, unless the command runs in the background; text inside a heredoc or a PowerShell here-string is not counted, unless the heredoc feeds a shell (bash, sh, zsh, dash, ksh) |
| PreToolUse | `pl guard-ask` | The first ask of a question in the ask-the-user dialog is refused once, to decide and go on, unless it is about an owner item such as a push or a delete (a dialog that mixes both is refused once, naming the questions that are yours to decide); the same question asked again is shown, however much later in the session. |

Set `PACKLEADER_NO_HOOK=1` before the first run to register none of them.

Before an upgrade, run `pl upgrade check`. It lists every running `pl` or `packleader` process (except the one
you run it from and its parents) and every `rh review`, because every session on the machine shares the installed
tool. A process counts when it is still there three seconds later, so the hooks of other sessions, which end after
about a second, do not. `pl upgrade check --wait 30` returns as soon as nothing is busy, after 30 minutes at the
latest: start it in the background, in one session only, because another waiting `pl` counts as busy too. The exit
code is 0 when the upgrade can start, 3 when something is busy and 4 when the version is not in the PyPI index yet.
`pl upgrade install` makes the same check and refuses with the same codes; with `--wait 30` it waits up to 30 minutes
first. It gives uv 180 seconds per download unless `UV_HTTP_TIMEOUT` is set. The install also passes uv the Python the tool already runs on (--python), so uv updates the tool in place instead of deleting and rebuilding its folder. When the install fails, it waits 30 seconds, tries once more without the uv cache and with --force, and then once with a plain --force (on Windows after another 30 seconds), which also rebuilds a half-removed tool. On Windows the install of pl itself waits until no pl.exe or packleader.exe runs, for about 5 minutes at most, and installs nothing if one still does; a `pl wait` or `pl waitfor` that keeps running blocks it. That install runs after pl exits and writes a log in the temp folder, and the next pl upgrade check says when that install failed (last install: failed (exit N), log <path>), and names the command that rebuilds the tool by hand (recover: uv tool install --force packleader==<version>); a failed foreground install names it too. When that version or a newer one is installed by now, the check says repaired since and names no command.

`pl upgrade install --beside` needs no quiet moment. It builds the new version in a folder of its own
(`packleader-versions/<version>` next to uv's tool folder), runs it once to see that it answers, and only then swaps
the `pl` and `packleader` launchers. What runs at that time ends on its own version, and a round starts its later steps
with the version it began on; the next `pl` call takes the new one. When a step fails, the old launchers stay or are put
back, and the exit code is 2. It is 4 when the version is not in the PyPI index yet, as in the first minutes after a
release; with `--wait 30` it tries again for up to 30 minutes. The scheduled check moves to the new version when you
have one. A version folder that no process uses is removed by a later `--beside` install once it is two days old. On Windows a
running `pl` of a version without this option holds its launcher: the swap then says so and changes nothing.
`uv tool list` goes on showing the version that uv installed itself; `uv tool install packleader@latest` works as before.

## Set up a project

Run this in the root of your git repository:

```sh
pl init --product shop --member app:implementer
# edit .packleader/product.toml as shown below
pl config check
pl rules install --root .
pl health
```

`pl init` writes `.packleader/product.toml`. A product has one or more members. A member is one
repository with one role. The file that `pl init` writes holds the member and commented examples.
You add three things yourself: the gates, the test command, and the implementer role.

In a project that already has `.packleader/product.toml`, skip `pl init`: it refuses to overwrite the file. Edit the file instead and start at `pl config check`.

```toml
version = "0.0.21"
schema = 1
product = "shop"

[members.app]
role = "implementer"
base = "main"
gates = { test = "python -m unittest discover -s tests" }
test_cmd = "python -m unittest {tests}"

[roles.implementer]
agent = "claude"
```

| Key | Why you need it |
|-----|-----------------|
| `gates` | Named shell commands that must exit 0 before a round is committed. Without a gate, nothing is proven. |
| `test_cmd` | The command for the red run. `pl verify` puts the round's test files in place of `{tests}` (or their class names in place of `{test_classes}`, or `FLAG` and a class name for each class in place of `{test_classes:FLAG}`: Gradle needs that, for example `./gradlew test {test_classes:--tests}`) and runs it on the base commit, where it must fail. |
| `[roles.implementer]` | The agent CLI that writes the code. `pl implement` stops with "roles.implementer is not set" without it. |

`pl config check` in 0.0.21 reports `ok` when `test_cmd` or `[roles.implementer]` is missing, so
check these two yourself. The judge role needs no entry: it defaults to the `claude` CLI.

**Line endings.** `pl verify` fails a round with "added line ends with CR" when the commit would store CRLF line endings
in a file whose base version has none. On this machine it reads the files as git would store them, so CRLF that exists only
on disk (git's default on Windows, `core.autocrlf=true`) is no problem. When the implementer has written CRLF that git would
store, `pl implement` (also with `--accept`) rewrites those files with LF at the end and names them; it leaves `.bat` and
`.cmd` files alone. For a file that needs CRLF, put a line such as `*.bat text eol=crlf` into `.gitattributes`. `[verify]`
`eol = "off"` in `product.toml` turns the check and the rewriting off. `pl round` runs this check before the gates on a local
round, so a line-ending problem stops it before a long gate run. A remote round runs the check on its host, Windows included,
and reads the bytes on disk there: on a Windows host run `git config core.autocrlf false` in the repository before you create
the first worktree. When the check cannot run there, verify fails and names the git command to run by hand.

After a fix of line endings only, run `pl verify` again; `pl commit` accepts a gate whose tree differs from the current one only in line endings, so the tests need not run again.

`pl verify`, `pl commit` and the tree check ignore an untracked `.radarhound/` folder in a local worktree, so a review run there does not count as part of the round. This works whether or not the project's git ignore rules list .radarhound.

`pl rules install` adds the working rules to `CLAUDE.md`. `pl health` is read-only and tells you
what is missing: the rules block, the hooks, or a conflict with your own `CLAUDE.md` text. With nag.model = "gemini" it also checks that GEMINI_API_KEY is set. A line that says the opposite ("never poll with sleep") is not reported. It prints config findings under Config: and session findings under Sessions:, and lists the long sleep calls it counts. The footer check reads the last finished reply of each interactive session: the last text before the next prompt or notice, not a progress line written before a tool call. claude -p runs and subagent transcripts are not counted. `pl health --trend` adds one line per day of the window: sessions, last replies without the footer, last replies that ask you for a go on something that is not yours to decide, and long sleep calls. With nag.model = "gemini" it adds a Nag model line: calls, model answers, replies sent back, fallbacks by reason, and p50/p95 latency.

`pl rules check` prints the version it found and the current one (`outdated: CLAUDE.md (v8, current v12; run pl rules install)`), and one `hook:` line that says whether the SessionStart hook delivers the rules. In a folder with no `.packleader` it prints `not a product folder` instead of the install hint, and exits 0 when the hook delivers the rules.

## Run one task

You do not type these commands yourself. You ask Claude Code for a change, and the rules block
tells it to work this way:

```sh
pl plan new add-discount                 # creates audit/01-add-discount/ with skeleton files
# the brain writes your request into source.md, then fills in plan.md and brief_app_r1.md
pl judge run --source audit/01-add-discount/source.md audit/01-add-discount/brief_app_r1.md
pl worktree add add-discount             # isolated worktree on a new branch, and prints its batch folder audit/01-add-discount
pl put --worktree add-discount audit/01-add-discount audit/01-add-discount/brief_app_r1.md
pl implement audit/01-add-discount       # returns at once and prints a job id
pl wait <job id>                         # ends when the agent has finished
pl round audit/01-add-discount -m "Add a percent discount"    # gate, verify, commit
pl policy show                           # may this be merged without asking? the last line names the product.toml it read
pl left                                  # every batch still open; exit 1 while any remain
```

The audit folder (`audit/01-add-discount`) is the "batch" that `pl put`, `pl implement` and
`pl round` take. [docs/demo.md](https://github.com/mohammedsaif1990/packleader/blob/main/docs/demo.md)
shows the real output of each of these commands.

| Step | Command | What it checks or does |
|------|---------|------------------------|
| Plan | `pl plan new` | Creates an audit folder. Every plan, brief, score and report is kept as a file. It numbers the folder itself: given audit/17-fix, or 17-fix when 17 is not above the next plan number, it uses the name fix. |
| Judge | `pl judge run` | First a program checks the document's form and resolves its `file:line` cites. Then a second model scores it from 0 to 10 against the request and the real code. Pass mark: 8. At least 3 tries for each document. When none passes, the first later try that scores above every earlier one is accepted (RESULT: accepted) and pl put places it; there is no cap, and 3 tries in a row with no new best score print a stall note while judging goes on. A run that gives no judgement (the reply cannot be read, the job failed, or you ended it with `pl job stop` and the job id that the run prints) uses no try. Two judges at the same commit take turns making the checkout, so both can run at once. The checkouts lie outside the project, under ~/.packleader/judge (or the folder that PACKLEADER_JUDGE_DIR names), so a search index of the project does not read them. Each run removes the checkouts that no run used for a day and, once they are 2 hours old, all but the last 3 of each member; it also removes the ones an older version left under .packleader/judge/wt in the main checkout. A --ref that is not in the repository is fetched once before pl gives up and says so. When a cite fails, it prints the checkout and ref it read the cites at (`cites read from: ...`) and, when the brief lies in a git tree whose HEAD is another commit of the same repository, a note naming that commit and the --ref to run it with. Each try in the judge history records the brief's git tree and its HEAD commit (doc_tree, doc_tree_head). Started in a linked worktree that has no .packleader/product.toml, it uses the main checkout's product root and prints a warning that says so. |
| Worktree | `pl worktree add` | One git worktree per task, so tasks run side by side and never touch your checkout. A repository with submodules gets them initialised in the new worktree, also on a member's host. A submodule that the main checkout already holds is taken from there, not cloned again (the new one goes on reading the objects of the main checkout), and one line for each submodule says so. When the main checkout's copy is shallow or lacks the commit, the submodule is copied from it or from another worktree of the repository that has the commit, still without the network. `pl worktree remove` also removes a clean worktree with submodules, but refuses while a submodule holds a stash or a commit that no remote has, because these would go with it. On a remote host it fetches the base's remote first (for example origin for origin/main), and a base with no local branch falls back to origin/<base>. |
| Put | `pl put` | Places the brief in the worktree and opens a round. The batch folder must exist; its `state.json` is written by `pl put` itself, never by hand. A bare brief name that is not in the current folder is looked up in the batch folder. It refuses a brief whose last judge try did not pass, or that changed since. The judge history is kept once per project, in .packleader/judge of the main checkout, so a brief judged in a linked worktree is found from the main checkout too: judge and put with the --root of the same project (the message names the folder searched). Run it from the main checkout: from inside a worktree it says so and names the main checkout. |
| Implement | `pl implement` | Runs the implementer agent on the brief as a background job. A failed run lists the files it left changed; `pl implement` on the same round then tries again. Until it succeeds, `pl gate`, `pl verify`, `pl commit` and `pl rebase` refuse the round, by name. A round whose job was killed before it recorded a result counts as failed, so `pl implement` retries it too. On a host, a connection that drops is waited out for ten minutes; after that the step is FAILED and names the job, which may still be running there, and `pl implement`, `--accept` too, refuses the round until that job has ended or `pl job stop` ended it. A run that ends DONE but leaves a changed Python file that does not compile counts as failed, and the file and line are printed. So does a run that changed no file. An agent that hits its usage limit after it wrote its report and changed files has done the step: it is DONE and no fallback agent starts. When the machine was suspended while the agent ran, the result says for how long; `pl judge run` says it when the run gave no judgement. When a try fails after the implementer wrote its report, the FAILED line ends with "; report written" and a line says the work may be complete. When you have checked that work, `pl implement --accept` (with --member and --round as for a retry) marks the step DONE instead: it needs the report and at least one changed file besides it, and on a local round the changed Python files must compile. The same command records work done outside `pl implement` (by hand, or by an agent you started yourself): write the report to `.packleader/run/report_<member>_r<round>.md` in the worktree first. When a DONE step left something out, `pl implement --again` runs the implementer once more on the same brief and worktree, as long as the round is not committed; the steps after it start over. |
| Gate | `pl gate` | Runs your own commands (tests, lint, build) on the result, on this machine or on a remote host over ssh. A gate result comes only from a command that pl ran itself, never from a file. |
| Verify | `pl verify` | Static checks on the diff, plus a "red run": the round's new tests must fail on the base commit. A red run that dies because a Node package is missing (`Cannot find package` or `Cannot find module` with a package name) does not count as red: verify fails with "red-on-base could not run" and asks for --red-evidence. The same goes for a red run whose output shows no failed test: when test_cmd exits with a code other than 0, its output must hold a result line of a test runner (such as "FAIL", "not ok", "2 failed", a name that ends in "Error" or a Dart or Flutter progress line with a failure count, as in "00:03 +12 -1: ...") or name a new test file. When the "Red on base:" clause of a test bullet says that the base does not compile, a compiler error in the output counts too; lines that only repeat the command (starting with "+ ", "> " or "$ ") do not count. Otherwise verify fails with "red-on-base not shown" and saves the run's whole output as red_<member>_r<round>.out in the batch folder. A test bullet in the brief whose "Red on base:" clause reads "none" (or that says "Regression guard (passes on base"), or that says "proven by gate <name>" for one of the member's gates, expects no red run; when every test bullet is like that the red run is skipped, and when every bullet names a gate no test file needs to change. An earlier round of the same worktree that is not committed yet counts too: when its brief has a test bullet that is red on base and no `pl verify` has seen its tests fail there, the red run is done for the later round as well, and `--no-red` is refused. When the tests run outside `test_cmd` (your own script, another machine), `pl verify --red-evidence FILE` (also on `pl round`) takes FILE, the output of that red run on the base, instead: it must name each new or changed test file, and its path and sha256 are kept in the round. A test file may be missing from FILE when no test bullet of the brief names it and every Do step that names it has a line "No test: Do N because ..."; when that would leave no file, FILE must name them all. Keep FILE outside the worktree. For a member on this machine the red run's base worktree gets a link to the round worktree's node_modules folder (a junction on Windows, a symlink elsewhere) when that folder exists, so Node tests find their packages; the link is removed with the base worktree and the real folder is never touched. A remote member gets the same link (a symbolic link on a posix host, a junction on a windows host) when its worktree has a `node_modules` folder. It also compares the test files with the base commit and prints a FLAG line that lists the tests a file lost, with those that the brief names listed apart; a test that another changed test file gained counts as moved. A test name in the report that no changed test file holds fails the round, unless a file of the base commit or of the round that is no document (`.md`, `.rst`, `.txt`) holds that name, or a changed file is called so. It knows the test functions of Python, Go, Rust, Kotlin, Java, Groovy, C#, Swift, JavaScript, TypeScript and Dart; a flag does not fail the round. A file that a diff in the brief deletes must be gone, or the round fails, because some implementers can only empty a file; any other file left empty is a FLAG. |
| Commit | `pl commit` | Commits only a round that is implemented, gated and verified. The gates that count are those in the member's `gates` table: when you rename or remove one, its old result in the round is ignored and a NOTE line names it. On a remote round the commit message is copied to the host with scp; a failed copy is tried once more after 5 seconds, and when that fails too nothing was committed and pl commit can be run again. With `--push` it then runs `git push -u origin HEAD` in the round's worktree (on the member's host for a remote round); a failed push exits 3 and the commit stays. `pl round --push` does the same after its commit. |

`pl round` runs gate, verify and commit in one call. It prints the path of the batch `state.json`, where the verify result of the round is kept. Before it starts a gate, it runs the checks of `pl verify` that need no test run; when one fails (for example, the red evidence does not name a new test file), it says so, stops with "stopped at verify before the gates" and starts no gate. When every gate is taken up from the last run, it skips this first check. Without `--red-evidence`, `pl verify` and `pl round` keep the file that the round's last verify accepted, as long as that file and the worktree are unchanged. When `pl round` stops at the gates while another gate job still runs, it names that job (`pl wait <id>` waits for it, `pl job stop <id>` stops it) before the stop line. When you run the same pl round again, it takes up each gate whose last job still runs or has passed, as long as the worktree and the gate's command are the same, and starts only the others; pl gate always starts them afresh. When a member's host gives no answer for 15 minutes, pl round stops with rc 2 and says so: the gates go on there, and the same pl round takes them up when the host answers. Add --push to push the branch after the commit. To let a long pl round go on when the session ends, start it as a job: `pl job start --tag round -- pl round BATCH -m "MESSAGE"`, then `pl wait <job id>`.

`pl drive next BATCH` reads the batch `state.json` and prints three lines: `next:` (the step), `command:` (the exact command to run, or `-` when the step is work for the session, for example a fix or a review) and `why:`. It changes nothing. `pl drive stop BATCH` writes the marker file `drive.stop` in the batch folder; while it exists `next` says `stopped`. `pl drive resume BATCH` removes it. The rules block (v12) tells a session to drive every card this way, cards that do not depend on each other side by side, and the `/pl-drive` slash command does it in Claude Code.

`pl drive judge BATCH --score N` records a judge score in `drive.log` and prints the decision: `pass` at the minimum (`--min`, else policy.min_judge_score, else 8), otherwise `again`; after four tries without a pass, the first try that scores above every earlier one is `accept`. There is no cap on tries. `pl drive review BATCH --real N --edge M` records a review (N findings to fix, M edge or rare ones) and prints `fix`, `done` (edge findings go to the backlog) or `stall` (the real count did not fall in three rounds; tell the owner). `pl drive log BATCH` prints the log.

`pl drive next` takes several batch folders, for example `pl drive next audit/01-add-discount audit/02-fix-login`, and a batch with several members names the step of each member. It then prints one block per member (`batch:`, `member:`, `next:`, `command:`, `why:` and `mode:`, which is `background` for implement, wait, round and blocked, `session` for work the session does, `none` for done or stopped) and a last line `start now: N in the background, M in this session`. Start every step it names side by side; `--member` and `--round` need one batch folder.

`pl drive blocked BATCH --kind memory` (or `--kind disk`, or `--kind network --host HOST --port PORT`) marks a batch blocked by the machine: it writes `drive.blocked`, records the block in `drive.log` and prints the sentence to say (`say:`), `fix: none on the allow-list` and the line to start in the background (`watch: pl waitfor --probe ...`). `--mb` (default 2048) is the free memory or disk to wait for, `--path` the folder whose disk counts (default the batch folder) and `--timeout` the minutes in the watch line (default 60). While it is blocked, `pl drive next` checks the probe once: still blocked, it says `next: blocked` with the watch line as its command (`mode: background`); passed, it removes the marker, prints `resumed: KIND (DETAIL)` and names the real next step. A stop wins over a block.

### The brief

`pl plan new` writes `brief_<member>_r1.md` as a skeleton with `TBD` marks. Before the judge model
is called, a program (`pl judge gate`) checks the form of the brief and refuses it when:

- a `TBD` is left outside code (lines in a fenced block and inline code spans are skipped); the problem names the line and the matched words;
- `## Inventory` is missing, or lacks one of its seven parts: Functions changed, Siblings,
  Registration, Edges, Harness, State readers, Tests pinning today;
- "Functions changed" lists callers without a grep or a count;
- a test bullet (`- T1 (Do 1): ...`, or in bold `- **T1** (Do 1): ...`) names no literal value to assert, or has no "Red on base:"
  clause that says why the test fails on the code as it is today;
  a test that passes on the base on purpose says "Regression guard (passes on base)" or "Red on base: none" instead.
- every test bullet is such a guard on a test that exists, and the brief names no test file that it changes: `pl verify` fails a round with test bullets and no changed test file. Name the test file under `## Do`, or take the bullets out and write "No test: Do N because ...". What counts as a test file is `test_globs` of the member, as in `pl verify`.
- a list line under `## Tests` names a Do item, as in `(Do 1)`, but does not start like a test bullet: it is not read as a test, and the problem names the line.
- a `## Do` item is named by no test bullet and by no "No test: Do N because ..." line; a range such as `(Do 1-3)` or `Do 2 to 4` names every item in it.
- every file the `## Do` list names in backticks is a test file (a path with a `tests`, `test`, `__tests__` or `spec` folder, a name that starts with `test_`, or one that ends `_test`, `.test` or `.spec` before its extension) and the brief does not say "test-only round" or "tests only"; an implementation brief must name the production file it changes.
- a phrase points at another rule instead of stating it (for example "mirrors"); the problem names the line and the phrase, and lines in a fenced block, such as a quoted diff, are skipped;
- a `file:line` cite does not resolve in the repository (`pl judge cites` runs this check alone). A cite may leave out the first folders of a path when only one file ends with the rest; when several do, the problem lists them.
With --member M, `pl judge gate` and `pl judge cites` read the cites in the repository of member M (its judge_path, else its path) first. `--cite-root DIR` (repeatable) adds a checkout of another member to the cites both read, as in `pl judge run`. `pl judge run` and `pl judge gate` also take `--cite-member ID[@REF]` (repeatable): the files of member ID at REF (default HEAD), from a checkout Packleader makes; a file the judged member holds too is read from the judged member. With it, `pl judge gate` reads the judged member at --ref (default HEAD), not as it is on disk.
Without --root, `pl judge gate` and `pl judge cites` read the cites from the git top-level folder of the current directory (so running them from a subfolder such as .spark works), or from the current directory when it is not in a git repository.
A cite to a file that exists on disk but is not tracked by git is a problem (`pl judge run` reads the committed files at --ref, so it would reject it); the folders given with --cite-root are read on disk and are not checked this way, and a folder that is not a git repository is not checked either.
A `--cite-root` folder that is a worktree of a repository already read is read before it, so its files as they are on disk count, also the ones not committed yet; a checkout of another repository is read last, and so is a folder in the member's own checkout when a ref is read, as that folder can be behind the ref. With `pl judge run` only the cite check reads that worktree: the judge model still reads the code at --ref; to judge against the worktree, use `--worktree`.
`pl judge gate --ref REF` checks the document against the member's repository at that commit, with the same check that `pl judge run --ref REF` makes first. `--worktree DIR`, on both commands, reads DIR, a worktree of that repository, as it is on disk: also files that are not committed yet, but no files that git ignores. DIR, its index and its branch stay as they are. --ref and --worktree cannot be used together, and with either `pl judge gate` takes one --root, the project. The judge is told that HEAD is then a snapshot on top of the worktree's commit.
When a cite fails, `pl judge gate` and `pl judge cites` print the folders they read the cites from (`cites read from: ...`); `pl judge gate` also prints, when the brief lies in a git tree that is none of those folders (a worktree, for example), a note naming that tree and the `--root` to run it with.
When the gate passes and code in the brief holds Unicode escapes (a backslash, `u` and four hex digits), a note above `GATE: ok` names the lines (`pl judge run` prints it too). Some implementers write the character in place of the escape. `pl verify` flags each of these escapes that no changed file holds.
When a product has more than one member and a cite of a file is not found, `pl judge run` adds a note that a file of another member's repository cannot be checked there.
A cite with no file name, such as :17, belongs to the last file named before it; a number glued to another word (host:port, a time, a file type the check does not know) is not a cite. When such a cite lies past the end of that file, the problem names the line of the document and says the cite had no file name.
Text inside fenced code (between a line that starts with three backticks or three tildes and the next line that starts with the same three) is not read for cites, so an example there is neither checked nor names the file of a later cite with no file name.

### The judge output

```text
model score 9 | Every citation checks out and all three asks are covered. [...]
- K/cosmetic (-0) Tests T1-T3 vs Do 2: [...]
COMPUTED 10
RESULT: ok 10
```

`model score` is the number the judge model gave. Each line below it is one finding: its
category letter, its severity (`blocking`, `minor` or `cosmetic`) and its cost. `COMPUTED` is 10
minus the costs, worked out by `pl` with fixed penalties, and it is the score that counts: 8 or
more passes. A cosmetic finding costs 0, so the two numbers can differ.

If you change a brief after it passed, `pl put` refuses it until it is judged again. With the limit at 0 the refusal names the setting. With [judge] edit_lines = N in product.toml, a change of at most N lines is placed anyway and recorded in the round; the judged text is kept next to the judge history.

If a gate fails, the round stays open. The brain reads the gate report, writes a fix brief and
runs another round. Every round keeps its brief, its report and its gate output in the audit
folder, so you can read later why a change was made.

## Long work

```sh
pl job start --tag build ./gradlew assemble      # start in the background
pl wait <job id>                                 # ends when the job ends; with --silent-min 15 also when for 15 minutes neither its output, nor that of a job it started, nor a file they change in a worktree has changed (exit code 3, the job goes on)
pl job list --running                            # every job that still runs, one line each
pl job stop <job id>                             # ends the job and every process it started (on a remote Windows host one whose parent has ended may stay); a pl job started inside it goes on
pl waitfor --pid 1234                            # the same for any process; a PID that was already gone gets a note on stderr
pl waitfor --file out/report.json --timeout 30   # or for a file to appear; add --nonempty when the file is made empty and filled later
pl waitfor --probe memory:2048 --timeout 30      # or for a check to pass: memory:MB free, disk:MB[:PATH] free, network:HOST:PORT reachable
pl status                                        # running, done and stalled jobs and the rounds of each batch, older ones under Older rounds
```

The rule for the session is: start it in the background, start the next independent task, and
let the notice wake you. A job that produces no output for a long time is marked as stalled, unless a job it started or a file they change in a worktree is newer.

pl job list and pl status ask each host once, for about 15 seconds. pl job list prints the jobs of this machine first; when a host gives no answer, its jobs are UNKNOWN (also shown with --running) and one line on stderr names the host and the reason.

When the host of a remote job gives no answer for 15 minutes, pl wait and pl watch end with a LOST line and exit code 6. The job may still run there: run the same pl wait again.

A judge or implementer run is stopped when its time limit is up (the agent's `timeout_s`, or `pl judge run --timeout`). Time the machine was asleep does not count.

## Policy

```sh
pl policy show
```

With `auto_merge_when_clean = false`, the brain asks you before every merge. With `true`, a clean
round is merged and reported afterwards. These always stop for you:

- a database schema change or migration
- a database write
- a deploy (a merge is not a deploy)
- an unresolved major review finding in a high-risk domain
- a test failure not proven to exist already on the base

Add your own with `extra_stop_for = ["..."]`. The judge loop and the review loop have no cap; `pl drive judge` and `pl drive review` decide when they end, and `max_review_fix_rounds` is a limit only when you set it.

`pl drive judge BATCH --from FILE` takes the score from the last `RESULT:` line of a saved `pl judge run` output instead of `--score`; a last `RESULT:` line with no score (`fail unscorable`, `fail job`) is an error and nothing is recorded. `pl drive review BATCH --from FILE` counts the findings of a Radarhound review JSON (`.radarhound/reviews/<id>.json`): a finding of severity Critical or Major in its `findings` list is real, any other is edge (the hidden ones, in `mode_hidden`, are not counted). A finding that you declined (`rh feedback <fp> decline --reason "..."`) still counts until a new review lists it under `suppressed`; in a high-risk domain a declined Critical or Major finding stays unresolved, so it stops for you. When the batch has rounds, `pl drive review` records the review on the round (`--member` and `--round` pick it, and the round must be committed), so `pl drive next` then says `done`, or `fix` while real findings remain.

The policy is advice that the session must read and follow. `pl` does not open or merge pull
requests, so it cannot enforce it.

## Command reference

| Command | Purpose |
|---------|---------|
| `pl init`, `pl config check` | Create and validate `.packleader/product.toml` |
| `pl config show`, `pl config get` | List every setting with its value and default, or print one value (`--json` for scripts). Read-only |
| `pl config set` | Change one setting in `product.toml` (`pl config set judge.max_items 3`), or remove it so the default applies (`--unset`). Other lines and comments stay; a comment at the end of the changed line is dropped. A list takes comma-separated items. A setting that fails the checks of `pl config check` is refused and the file stays as it was |
| `pl plan new`, `pl plan split-check` | Create an audit folder; check that child plans cover a parent plan |
| `pl judge run`, `prompt`, `score`, `gate`, `cites` | Judge a document, or run one part of the judging alone. `pl judge run` takes `--cite-root DIR` to resolve cites in DIR, a checkout of another member (repeatable); `gate` and `cites` take it too. `run` and `gate` also take `--cite-member ID[@REF]`, which reads member ID at REF (repeatable) |
| `pl worktree add`, `list`, `remove` | Manage task worktrees |
| `pl put`, `pl implement` | Open a round with a judged brief; run the implementer |
| `pl gate`, `pl verify`, `pl commit`, `pl round` | Prove and commit a round |
| `pl left` | Every batch still open: a planned batch with no round, a round not committed. Add a line `Closed: <why>` to a plan.md to close a batch that will get no round. Exit 1 while any remain. |
| `pl rebase` | Record a round's new base after you rebase its worktree. When you moved the worktree to a newer base, or to a history without the old one, and did not run it, `pl verify` and `pl round` stop before any test runs and `pl commit` refuses, and each names the `pl rebase` line to run. When the worktree holds commits that `pl commit` did not make, `pl round` stops before the gates and again before the red run, and names those commits and, when no merge is among them, the `git reset --soft` line that takes them back. When the old base is not in the new history, for example a scratch commit, name the new one with `--onto COMMIT`; HEAD of the worktree must be that commit. |
| `pl drive next`, `stop`, `resume`, `judge`, `review`, `log`, `blocked` | Name the next step of a round from its `state.json` (put, implement, wait, fix, round, review, triage, done); `stop` writes a marker that makes it say `stopped` until `resume`; judge, review and log decide and record the two loops; blocked waits for a machine block to clear; the why line of the review step names the pl drive review command that records it |
| `pl job start`, `state`, `stop`, `list`; `pl watch`, `pl wait`, `pl waitfor`, `pl status` | Background jobs |
| `pl policy show`, `verdict` | The merge policy; in a linked worktree, `show` adds a note line when the main checkout's product.toml gives another policy |
| `pl rules show`, `install`, `check` | The rules block in `CLAUDE.md` |
| `pl nag`, `pl guard-sleep`, `pl guard-ask` | Claude Code hooks |
| `pl tokens`, `pl health` | Token use per day and project; a health check |
| `pl health --install-commands` | Write the `/pl-health`, `/pl-fix`, `/pl-config` and `/pl-drive` slash commands to `~/.claude/commands`; in Claude Code, `/pl-config` shows the settings, `/pl-config judge.max_items` reads one and `/pl-config judge.max_items 3` changes it; `/pl-drive audit/01-add-discount` runs `pl drive next` and each step it names until the round is done or stopped, `/pl-drive audit/01-add-discount audit/02-fix-login` drives both side by side, and `/pl-drive audit/01-add-discount stop` stops it |
| `pl agent list`, `show`, `canary` | Agent templates, and a live test of one agent. When the test found that the agent cannot run shell commands on this machine, `pl implement` says so at each start |
| `pl upgrade check`, `install` | Upgrade only when no job runs; `--wait 30` waits up to 30 minutes for that; `install --beside` upgrades while other sessions work |

## Config reference

The file is `.packleader/product.toml`. Run `pl config check` after every edit: it names each
error and warns about unknown keys.
`pl config show` lists the settings below with the value in effect and whether the file sets it; `pl config get judge.max_items` prints one value.
`pl config set KEY VALUE` writes a setting and `pl config set KEY --unset` removes it.
In Claude Code, `/pl-config` does the same (install it with `pl health --install-commands`).

| Key | Meaning |
|-----|---------|
| `version`, `schema`, `product` | The `pl` version that wrote the file, the schema number (1), and the product name |
| `[members.<id>]` | One repository |
| `role` | The member's role, for example `implementer` |
| `base` | The branch that rounds start from |
| `path`, `remote` | Where the repository is, when it is not the project root. For a member with a `host`, `path` is the repository on that host (a separate `host_path` key is not needed: `judge_path` is the clone on this machine) |
| `judge_path` | A clone of the repository on this machine that `pl judge run` reads. A member on another host needs it. `pl config check` names a member on another host that lacks it |
| `forge` | `github`, `gitlab` or `none` |
| `host` | A host from `[hosts]`; the default is this machine |
| `gates` | Named shell commands. A gate passes when its exit code is 0. So the command must wait until its work has ended: a script that only starts the tests in the background or on another machine makes the gate pass at once. `pl verify` starts when all gate commands have returned, and `test_cmd` then puts the base code where it runs; when both use one checkout on another machine, a gate run that still goes on there would test the base code. On this machine a gate runs in the system shell: `/bin/sh` on Linux and macOS, `cmd.exe` on Windows. On a member's host from `[hosts]`, it runs under `sh -c` when the host's `os` is `linux` or `macos`, and under `cmd /c` on a `windows` host (or `powershell -NoProfile -Command` when the host has `shell = "powershell"`); on a `windows` host a double quote in it is refused, and `pl config check` warns about it |
| `gate_cwd` | The folder inside the worktree where the gates run |
| `test_cmd`, `test_globs` | The command and the file patterns for the red run in `pl verify`. `test_globs` also says which files count as test files: when a brief has test bullets and no changed file matches, verify fails and prints the patterns it used |
| `busy_rc` | An exit code (1-255) that your `test_cmd` returns when it could not run, for example while another build holds the machine. `pl verify` then reports the red run as not run and fails the round, instead of reading that code as red. Without it verify can only judge by the output, and says "red-on-base not shown" |
| `head_test` | `true`: after the red run `pl verify` runs `test_cmd` once more, with the same test files, on the round's own code in its worktree, where it must exit 0. Set it when no gate runs new tests: the red run alone does not show that the new code compiles or that its tests pass. `verify.red_timeout_s` is its limit too. It is left out with `--no-red` and with `--red-evidence`, also when verify takes that evidence up again by itself. Default `false`; `pl round` prints a hint when a member has neither gates nor `head_test` |
| `known_failures`, `gate_retry` | Tests that are known to fail on the base, and a retry count for flaky gates |
| `gates_serial` | `true`: `pl round` runs the member's gates one after the other, in the order they stand in `gates`, and stops at the first one that fails; `pl gate` takes one name at a time and refuses while another gate of the round runs. For gates that share a build folder or a checkout. Default `false`: all start at once |
| `[roles.judge]`, `[roles.inventory]`, `[roles.implementer]` | Which agent takes each role: `agent`, `model`, `effort`, `fallback` |
| `[hosts.<name>]` | A remote machine: `ssh` (an alias from your ssh config), `os`, `shell`, `work_root`, `live_paths`, `busy`, `busy_wait` (minutes `pl gate` waits for a busy process to end; 0 or unset refuses at once) |
| `[agents.<name>]` | Your own agent template: `rw`, `ro`, `model`, `effort`, `env`, `fallback_patterns`, `timeout_s`, `host` |
| `[judge]` | `rules`: text files added to the judge prompt; `edit_lines`: how many lines of a judged brief `pl put` accepts as changed (default 0); `max_items`: the most items a brief's ## Do section may hold (default 5); pl plan new writes it into the brief skeleton |
| `[verify]` | `eol`: `"lf"` (default) fails a round that would store CRLF lines in a file that had none, and lets `pl implement` rewrite such files with LF; `"off"` skips both; `flag_keywords`; an added `[REDACTED]` that the brief does not hold is always flagged; `scope`: `"flag"` (default) flags a changed file that the brief does not name (by its path, its file name or a pattern in backticks such as `lib/l10n/app_*.arb`, where `*` stays in one folder and `**` crosses folders; a pattern with a file type only, such as `*.json`, names nothing), a change away from the lines the brief cites, a line removed next to the lines the brief names (`:12`, `line 12`, `lines 12 to 14`) that the brief does not quote, a file that loses far more lines than the brief cites, a test file that lost test functions and a code block of five lines or more that a changed file holds almost, but not exactly, as the brief gives it (the flag names the lines that differ; a diff with `@@` headers is read hunk by hunk, with the lines it keeps between two changes), `"off"` skips that check; `red_timeout_s` (default 1800): the seconds the red run may take, the wait for a busy host included |
| `[policy]` | `auto_merge_when_clean`, `auto_push_when_clean`, `extra_stop_for` |
| `[commit]` | `trailer`: text that `pl commit` and `pl round` add at the end of every commit message, such as a `Co-Authored-By:` line; a line the message already has is not added again |
| `[nag]` | `model`: `"off"` (default, the built-in checks) or `"gemini"` (see the Stop hook); `scrub_file`: a file of words, one per line, blanked out of a reply before it is sent; when set but unreadable, nothing is sent; on Windows a GEMINI_API_KEY that a running process does not have is read from the user's variables, elsewhere one set after Claude Code started reaches its hooks only after a restart; pl health warns when nag.model is gemini but the key is missing; `pl rules show` says it too, after the rules, so a session hears it at its start |

`pl init` writes a file with commented examples for the optional sections.

## Environment variables

| Variable | Effect |
|----------|--------|
| `PACKLEADER_NO_HOOK=1` | Register no hooks in `~/.claude/settings.json` |
| `PACKLEADER_NO_NAG=1` | Silence the Stop hook |
| `PACKLEADER_NO_KEEP_GOING=1` | The Stop hook checks only the first stop of a turn and does not ask whether to stop |
| `PACKLEADER_NO_DECIDE=1` | A reply that ends on a question to the owner is not sent back, the ask-the-user dialog is never refused, and the model is not asked, so no reply is sent back for work left. |
| `PACKLEADER_NO_GUARD=1` | Allow long `sleep` commands |
| `PACKLEADER_NO_PARALLEL_NAG=1` | No nudge towards parallel work while a job runs. |
| `PACKLEADER_NO_BLOCK_CHECK=1` | A line of a Left block that hands a machine block to the owner is not sent back. |
| `PACKLEADER_NAG_MODEL` | `gemini` or `off`: overrides `nag.model` |
| `GEMINI_API_KEY` | The Google AI Studio key the nag model uses; sent only in the request header |
| `PYTHONIOENCODING` | `pl` reads stdin and writes its output as UTF-8, also to a file or a pipe on Windows; set this Python variable to choose another encoding |

## Tools around it

| Tool | Role |
|------|------|
| [Claude Code](https://claude.com/claude-code) | The brain: plans, briefs, reads reports, drives `pl` |
| Claude Sonnet, through the `claude` CLI | The judge (any agent template can take the role) |
| `claude`, `muse`, `codex`, `opencode`, `agy` | Implementer agents, set per role, with a fallback list. A run whose output ends in three model-turn retries after a transport error is stopped (checked every 30 seconds) and the next agent in the list is tried; with none left, pl says the model endpoint looks unreachable |
| git worktrees | One isolated checkout per task |
| ssh | Jobs, gates and git on remote hosts. A connection that cannot be opened (timed out, refused, unknown host, or a login the host turned away) is tried five times, with waits of 5, 10, 30 and 60 seconds; then pl stops and says that nothing ran on the host. When a connection drops while pl only asks for something (a job's state or output, the changed files, a tree), pl asks again up to three times; a command that starts or changes something is not repeated, and the message says that it may have run on the host |
| Radarhound (`rh`) | Optional code review of a round |
| `gh`, `glab` | Pull and merge requests, run by the brain |
| [uv](https://docs.astral.sh/uv/) | Install and upgrade |
| GitHub Actions | CI on three systems; releases to PyPI and npm |

Packleader itself uses only the Python standard library.
