# How we use it

Packleader was built with Packleader, and four other projects run on it: mobile and web apps and a
code review tool. One developer drives them, with one Claude Code session per project. This page
shows figures and examples from that use. The examples about Packleader itself are verbatim; the
other projects are described without their names.

## Figures

Up to release 0.0.21:

| | |
|---|---|
| Backlog items delivered on Packleader itself | 97 |
| Audit folders (judged plans and briefs) | 102 |
| Field notes filed by the projects against the tool | 123 |
| Tests in the suite | 686 |
| CI | Linux, Windows and macOS, on Python 3.12 and 3.13 |
| Tagged releases | 21 in 11 days |

These numbers come from our own working folder, which is not public. The commit history, the
tests and the CI runs in this repository are.

## What the judge finds

Three verdicts on briefs for changes to Packleader, shortened at the `[...]` marks. The file and
line numbers point into this repository at the time of the brief.

**A design that could not work on Linux** (score 6, failed; second try 9; shipped in 0.0.14):

```text
- J/blocking (-2) D1 step 3 (pid_matches) / T1 / jobs.py:408, 465-483: The wrapper is a child of
  the canary or test process that Popen'd it, and nothing reaps it. The dead wrapper stays a
  zombie, pid_alive's os.kill(pid, 0) succeeds, and pid_matches stays True. kill_leftovers then
  returns False at step 3, so T1 fails and the canary cleanup kills nothing. [...]
  => On POSIX, call os.waitpid(pid, os.WNOHANG) (ignore ChildProcessError) before the pid_matches
  check in step 3. [...]
```

**A test that would fail on correct code** (score 8, passed; the brief was fixed before the
implementation run):

```text
- H/blocking (-2) T1 test_bl91_t1_gate_running_fatal_line_keeps_waiting: It says 'exactly one
  event, kind DONE' for RUNNING then DONE. watch yields an ALIVE event on poll 1 (jobs.py:1011,
  (poll-1) % alive_every == 0) before the DONE. The list is [ALIVE, DONE], so the test fails on
  correct code, and the implementer cannot run tests to notice. => Assert that no FAILED event
  appears and that the last event is DONE with rc=0. [...]
```

**Wrong line numbers and an unstated error case** (score 8, passed):

```text
- C/minor (-1) commit.py:115 (HEAD moved after put): The string 'HEAD moved after put' is at
  commit.py:117, not 115. => Cite commit.py:117.
- H/minor (-0) D2.5 merge-base --is-ancestor: _git_bytes returns None for any non-zero exit. A
  git error such as exit 128 for an unreadable object is reported as 'does not contain the round
  base', and no spec text tells the two apart. => State that any None from this call is treated
  as not-an-ancestor and the git message is dropped, or append the err text to the refusal.
```

The second example also shows a weakness: one blocking finding costs 2 points, so a brief can
pass at 8 with a real defect in it. We fix blocking findings before the implementation
run, but the tool does not force that.

## What it changed for us

- **Errors caught on paper.** In one day of five small changes, the judge found a problem in most
  of the briefs: wrong line cites, a test that pinned the wrong event order, an unstated rule for
  an error case. Each was a short text fix instead of a failed implementation run.
- **Problems become fixes.** Each project writes one line to a field notes file when the tool
  misleads it. Example: a test suite printed a git `fatal:` line on purpose, and the job watcher
  took it for a crash and stopped the round while the gate went on and passed. The note became a
  backlog item, and gate jobs are now judged by their exit code alone.
- **Less waiting.** Sessions used to sit idle during a 15-minute test run. The rules and the Stop
  hook now push the session to the next independent task, so several items run side by side in
  separate worktrees.
- **Silent failures are seen.** A remote build that hangs without output is marked as stalled
  instead of holding a session until someone looks.
- **Nothing leaves by accident.** Merges follow the policy list, and pushes, releases and deploys
  stop for the owner.

## What still hurts

- A full round on a small change can take over half an hour, most of it the test suite.
- The judge costs tokens on every brief, and it sometimes asks for cosmetic changes.
- A brief can pass with one blocking finding (see above).
- Setting up a remote host takes care: ssh aliases, paths and shells differ per machine.
- Running many test suites side by side exposed timing-sensitive tests of our own. Parallel work
  finds flaky tests; it does not fix them.
- One developer on one main machine is a narrow base. We expect problems on setups we have not
  tried, and we want to hear about them in the
  [issues](https://github.com/mohammedsaif1990/packleader/issues).
