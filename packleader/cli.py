"""Command line interface for Packleader."""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import shutil
import sys
import threading
import time
from pathlib import Path

from . import __version__, banner, config, install_check
from . import jobs
from .agents import canary
from .agents import template
from .agents.shipped import SHIPPED
from .product import Product


def _bad_poll(value) -> bool:
    return not math.isfinite(value) or value <= 0


_BATCH_DIR_HELP = "audit folder made by pl plan new, or another folder that exists (pl put writes its state.json), for example audit/01-add-discount"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pl",
        description="Packleader: a delivery pipeline for Claude Code",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="packleader " + __version__,
    )
    sub = parser.add_subparsers(dest="command")
    config_parser = sub.add_parser("config", help="inspect the pack configuration")
    config_sub = config_parser.add_subparsers(dest="config_command")
    config_sub.required = True
    check_parser = config_sub.add_parser("check", help="validate product.toml")
    check_parser.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    show_parser = config_sub.add_parser("show", help="list the settings and their values")
    show_parser.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    show_parser.add_argument(
        "--json",
        action="store_true",
        help="print JSON output",
    )
    get_parser = config_sub.add_parser("get", help="print one setting's value")
    get_parser.add_argument(
        "key",
        help="setting name, for example judge.max_items",
    )
    get_parser.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    get_parser.add_argument(
        "--json",
        action="store_true",
        help="print JSON output",
    )
    set_parser = config_sub.add_parser("set", help="change one setting in product.toml")
    set_parser.add_argument(
        "key",
        help="setting name, for example judge.max_items",
    )
    set_parser.add_argument(
        "value",
        nargs="?",
        default=None,
        help="new value; a list takes comma-separated items",
    )
    set_parser.add_argument(
        "--unset",
        action="store_true",
        help="remove the setting so the default applies",
    )
    set_parser.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    init_parser = sub.add_parser("init", help="create .packleader/product.toml")
    init_parser.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    init_parser.add_argument(
        "--product",
        default=None,
        help="product name (default: directory name)",
    )
    init_parser.add_argument(
        "--member",
        action="append",
        default=None,
        help="member ID:ROLE[:BASE] (repeatable)",
    )
    job_parser = sub.add_parser("job", help="manage background jobs")
    job_sub = job_parser.add_subparsers(dest="job_command")
    job_sub.required = True
    job_start = job_sub.add_parser("start", help="start a background job")
    job_start.add_argument("--root", default=".", help="project root")
    job_start.add_argument("--cwd", default=None, help="working directory")
    job_start.add_argument("--tag", default="job", help="job tag")
    job_start.add_argument("--host", default=None, help="remote host alias")
    job_start.add_argument("--host-dir", default=None, help="remote host dir")
    job_start.add_argument("--host-os", default=None, choices=("windows", "posix"), help="remote host os")
    job_start.add_argument("--expect", action="append", default=[], dest="expect", help="output file the job must write (relative to root, or absolute); repeatable")
    job_start.add_argument(
        "cmd", nargs=argparse.REMAINDER, default=[], help="command to run"
    )
    job_state = job_sub.add_parser("state", help="show job state")
    job_state.add_argument("job_id", help="job id")
    job_state.add_argument("--root", default=".", help="project root")
    job_stop = job_sub.add_parser("stop", help="stop a running job")
    job_stop.add_argument("job_id", help="job id")
    job_stop.add_argument("--root", default=".", help="project root")
    job_list = job_sub.add_parser("list", help="list the jobs of a project")
    job_list.add_argument("--root", default=".", help="project root")
    job_list.add_argument("--running", action="store_true", help="only jobs that still run, or whose state is unknown")
    watch_parser = sub.add_parser("watch", help="watch a job until it ends")
    watch_parser.add_argument("job_id", help="job id")
    watch_parser.add_argument("--root", default=".", help="project root")
    watch_parser.add_argument("--report", default=None, help="report file")
    watch_parser.add_argument(
        "--poll", type=float, default=60.0, help="poll interval in seconds"
    )
    watch_parser.add_argument(
        "--silent-min",
        type=float,
        default=12.0,
        help="minutes without change before SILENT",
    )
    watch_parser.add_argument(
        "--activity",
        action="append",
        default=[],
        dest="activity",
        help="activity glob (relative to root, or absolute)",
    )
    wait_parser = sub.add_parser("wait", help="wait for jobs to finish")
    wait_parser.add_argument("job_id", nargs="+", help="job id (one or more)")
    wait_parser.add_argument("--root", default=".", help="project root")
    wait_parser.add_argument(
        "--poll", type=float, default=60.0, help="poll interval in seconds"
    )
    wait_parser.add_argument(
        "--silent-min",
        type=float,
        default=None,
        help="end with SILENT (exit code 3) when a job's output has not grown for this many minutes (default: never)",
    )
    waitfor_parser = sub.add_parser("waitfor", help="wait for a process to exit, a file to appear or a probe to pass")
    waitfor_parser.add_argument("--pid", type=int, default=None)
    waitfor_parser.add_argument("--file", default=None, dest="file_path")
    waitfor_parser.add_argument("--nonempty", action="store_true", help="with --file: wait until the file holds something, not only until it exists")
    waitfor_parser.add_argument("--probe", default=None, help="wait until a check passes: memory:MB (free memory), disk:MB[:PATH] (free disk) or network:HOST:PORT (reachable)")
    waitfor_parser.add_argument(
        "--poll", type=float, default=5.0, help="poll interval in seconds"
    )
    waitfor_parser.add_argument(
        "--timeout", type=float, default=None, help="give up after this many minutes"
    )
    status_parser = sub.add_parser("status", help="show job status")
    status_parser.add_argument("--root", default=".", help="project root")
    status_parser.add_argument(
        "--json", action="store_true", help="print JSON output"
    )
    status_parser.add_argument(
        "--peek",
        action="store_true",
        help="show output without updating the seen file",
    )
    status_parser.add_argument(
        "--backlog", default=None, help="backlog file"
    )
    left_parser = sub.add_parser("left", help="list open batches and rounds; exit 1 while any remain")
    left_parser.add_argument("--root", default=".", help="project root")
    left_parser.add_argument(
        "--json", action="store_true", help="print JSON output"
    )
    policy_parser = sub.add_parser("policy", help="show the auto-merge policy")
    policy_sub = policy_parser.add_subparsers(dest="policy_command")
    policy_sub.required = True
    policy_show = policy_sub.add_parser("show", help="show the effective policy")
    policy_show.add_argument("--root", default=".", help="project root holding .packleader/product.toml")
    policy_verdict = policy_sub.add_parser("verdict", help="print whether a clean round may auto-merge")
    policy_verdict.add_argument("--root", default=".", help="project root holding .packleader/product.toml")
    policy_verdict.add_argument("--judge-score", type=int, required=True)
    policy_verdict.add_argument("--judge-tries", type=int, default=1)
    policy_verdict.add_argument("--judge-accepted", action="store_true", default=False)
    policy_verdict.add_argument("--diff-verified", action="store_true", default=False)
    policy_verdict.add_argument("--gates-green", action="store_true", default=False)
    policy_verdict.add_argument("--preexisting-ok", action="store_true", default=False)
    policy_verdict.add_argument("--review-major", type=int, required=True, help="Critical and Major findings in the `findings` list of the last review")
    policy_verdict.add_argument("--review-fix-rounds", type=int, required=True)
    policy_verdict.add_argument("--stop", action="append", default=[])
    from . import nag_scan as _nag_scan
    nag_parser = sub.add_parser("nag", help="Stop hook: point an idle session at the backlog; `scan` and `schedule` for the OS-scheduled check")
    nag_sub = nag_parser.add_subparsers(dest="nag_action")
    scan_parser = nag_sub.add_parser("scan", help="list idle sessions with open backlog")
    scan_parser.add_argument("--home", default=None, help="home directory (default: Path.home())")
    scan_parser.add_argument("--idle-minutes", type=_nag_scan._non_negative_int, default=30, help="minimum idle minutes (default: 30)")
    scan_parser.add_argument("--max-age-hours", type=_nag_scan._positive_int, default=24, help="maximum age hours (default: 24)")
    scan_parser.add_argument("--notify", action="store_true", help="send one desktop notification for new idle sessions")
    schedule_parser = nag_sub.add_parser("schedule", help="install, remove or show the OS-scheduled check")
    schedule_sub = schedule_parser.add_subparsers(dest="schedule_action")
    schedule_sub.required = True
    schedule_sub.add_parser("install", help="install the OS-scheduled check")
    schedule_sub.add_parser("remove", help="remove the OS-scheduled check")
    schedule_sub.add_parser("show", help="show the OS-scheduled check")
    sub.add_parser("guard-sleep", help="PreToolUse hook: refuse long sleep polling")
    sub.add_parser("guard-ask", help="PreToolUse hook: refuse once a question that is not the owner's")
    tokens_parser = sub.add_parser("tokens", help="token use per day and project from Claude Code transcripts")
    tokens_parser.add_argument("--days", type=int, default=7, help="days to cover (default: 7)")
    tokens_parser.add_argument("--project", default=None, help="only labels holding this substring")
    tokens_parser.add_argument("--dir", default=None, help="transcripts directory")
    tokens_parser.add_argument("--json", action="store_true", help="print JSON output")
    health_parser = sub.add_parser("health", help="read-only check of the rules, hooks and recent sessions")
    health_parser.add_argument("--root", default=".", help="project root")
    health_parser.add_argument("--dir", default=None, help="transcripts directory")
    health_parser.add_argument("--home", default=None, help="home directory (default: Path.home())")
    health_parser.add_argument("--days", type=int, default=7, help="days to cover (default: 7)")
    health_parser.add_argument("--json", action="store_true", help="print JSON output")
    health_parser.add_argument("--trend", action="store_true", help="also show the counts per day")
    health_parser.add_argument("--install-commands", action="store_true", help="write the /pl-health, /pl-fix, /pl-config and /pl-drive slash commands to ~/.claude/commands")
    judge_parser = sub.add_parser(
        "judge", help="build judge prompts and score replies"
    )
    judge_sub = judge_parser.add_subparsers(dest="judge_command")
    judge_sub.required = True
    judge_prompt = judge_sub.add_parser("prompt", help="build a judge prompt")
    judge_prompt.add_argument("document", help="document file (UTF-8)")
    judge_prompt.add_argument(
        "--source", required=True, help="source file (UTF-8)"
    )
    judge_prompt.add_argument("--repo", required=True, help="repository path")
    judge_prompt.add_argument("--branch", required=True, help="branch name")
    judge_prompt.add_argument("--sha", required=True, help="HEAD sha")
    judge_prompt.add_argument("--out", required=True, help="output file (UTF-8)")
    judge_prompt.add_argument(
        "--rules", action="append", default=[], help="rules file (repeatable)"
    )
    judge_prompt.add_argument(
        "--server-note", default="", help="server note text"
    )
    judge_score = judge_sub.add_parser(
        "score", help="score a raw model reply"
    )
    judge_score.add_argument("raw", help="raw reply file (UTF-8)")
    judge_gate = judge_sub.add_parser("gate", help="run the pre-judge gate")
    judge_gate.add_argument("file", help="document file (UTF-8)")
    judge_gate.add_argument(
        "--root",
        action="append",
        default=None,
        help="root directory (repeatable)",
    )
    judge_gate.add_argument("--member", default=None, help="member id: its repository is the first root")
    judge_gate.add_argument("--cite-root", action="append", default=None, dest="cite_roots", help="another directory whose files the cites may name, read as it is on disk (repeatable)")
    judge_gate.add_argument("--cite-member", action="append", default=None, dest="cite_members", metavar="ID[@REF]", help="another member whose files at REF (default HEAD) the cites may name (repeatable)")
    judge_gate_at = judge_gate.add_mutually_exclusive_group()
    judge_gate_at.add_argument("--ref", default=None, help="check against the member's repository at this ref, as pl judge run does")
    judge_gate_at.add_argument("--worktree", default=None, metavar="DIR", help="check against DIR, a worktree of the member's repository, as it is on disk")
    judge_cites = judge_sub.add_parser(
        "cites", help="resolve file:line cites"
    )
    judge_cites.add_argument("file", help="document file (UTF-8)")
    judge_cites.add_argument(
        "--root",
        action="append",
        default=None,
        help="root directory (repeatable)",
    )
    judge_cites.add_argument("--member", default=None, help="member id: its repository is the first root")
    judge_cites.add_argument("--cite-root", action="append", default=None, dest="cite_roots", help="another directory whose files the cites may name, read as it is on disk (repeatable)")
    judge_run = judge_sub.add_parser("run", help="run a judged try")
    judge_run.add_argument("document", help="document file (UTF-8)")
    judge_run.add_argument(
        "--source", required=True, help="source file (UTF-8)"
    )
    judge_run.add_argument("--root", default=".", help="project root")
    judge_run.add_argument("--member", default=None, help="member id")
    judge_run_at = judge_run.add_mutually_exclusive_group()
    judge_run_at.add_argument(
        "--ref", default="HEAD", help="ref to judge at"
    )
    judge_run_at.add_argument("--worktree", default=None, metavar="DIR", help="judge against DIR, a worktree of the member's repository, as it is on disk")
    judge_run.add_argument(
        "--timeout", type=int, default=None, help="minutes per try"
    )
    judge_run.add_argument(
        "--extra-try",
        action="store_true",
        help="run again after 3 runs in a row gave no judgement",
    )
    judge_run.add_argument("--parent", default=None, help="parent plan file (UTF-8): its Goal and Constraints become fixed context")
    judge_run.add_argument("--cite-root", action="append", default=None, dest="cite_roots", help="another directory whose files the cites may name, read as it is on disk (repeatable)")
    judge_run.add_argument("--cite-member", action="append", default=None, dest="cite_members", metavar="ID[@REF]", help="another member whose files at REF (default HEAD) the cites may name (repeatable)")
    plan_parser = sub.add_parser("plan", help="manage audit plans")
    plan_sub = plan_parser.add_subparsers(dest="plan_command")
    plan_sub.required = True
    plan_new = plan_sub.add_parser("new", help="create an audit folder skeleton")
    plan_new.add_argument("slug", help="plan slug")
    plan_new.add_argument("--root", default=".", help="project root")
    plan_new.add_argument("--member", default=None, help="member id")
    plan_split_check = plan_sub.add_parser("split-check", help="check that child plans cover a parent plan")
    plan_split_check.add_argument("parent", help="parent plan file")
    plan_split_check.add_argument("children", nargs="+", help="child plan files")
    plan_split_check.add_argument("--root", default=".", help="project root holding .packleader/judge")
    worktree_parser = sub.add_parser("worktree", help="manage local member worktrees")
    worktree_sub = worktree_parser.add_subparsers(dest="worktree_command")
    worktree_sub.required = True
    worktree_add = worktree_sub.add_parser("add", help="add a worktree for a slug")
    worktree_add.add_argument("slug", help="worktree slug")
    worktree_add.add_argument("--root", default=".", help="project root")
    worktree_add.add_argument("--member", default=None, help="member id")
    worktree_add.add_argument("--base", default=None, help="base ref")
    worktree_list = worktree_sub.add_parser("list", help="list worktrees")
    worktree_list.add_argument("--root", default=".", help="project root")
    worktree_list.add_argument("--member", default=None, help="member id")
    worktree_remove = worktree_sub.add_parser("remove", help="remove a worktree")
    worktree_remove.add_argument("slug", help="worktree slug")
    worktree_remove.add_argument("--root", default=".", help="project root")
    worktree_remove.add_argument("--member", default=None, help="member id")
    put_parser = sub.add_parser("put", help="place a judged brief and open a round")
    put_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    put_parser.add_argument("brief", help="judged brief file (UTF-8); a bare file name is also looked up in batch_dir")
    put_parser.add_argument("--worktree", required=True, help="worktree slug")
    put_parser.add_argument("--root", default=".", help="project root")
    put_parser.add_argument("--member", default=None, help="member id")
    implement_parser = sub.add_parser("implement", help="run the implementer role on a put round")
    implement_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    implement_parser.add_argument("--root", default=".", help="project root")
    implement_parser.add_argument("--member", default=None, help="member id")
    implement_parser.add_argument("--round", type=int, default=None, help="round number")
    implement_how = implement_parser.add_mutually_exclusive_group()
    implement_how.add_argument(
        "--accept", action="store_true",
        help="keep the work of a FAILED try, or work done outside "
        "pl implement: mark the implement step DONE "
        "once you have checked the report and the files",
    )
    implement_how.add_argument(
        "--again", action="store_true",
        help="run a DONE step once more on the same worktree and brief, "
        "for what the implementer left out",
    )
    gate_parser = sub.add_parser("gate", help="run a member's gates on an implemented round")
    gate_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    gate_parser.add_argument("names", nargs="+", help="gate names to run")
    gate_parser.add_argument("--root", default=".", help="project root")
    gate_parser.add_argument("--member", default=None, help="member id")
    gate_parser.add_argument("--round", type=int, default=None, help="round number")
    verify_parser = sub.add_parser("verify", help="run static checks on an implemented round")
    verify_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    verify_parser.add_argument("--root", default=".", help="project root")
    verify_parser.add_argument("--member", default=None, help="member id")
    verify_parser.add_argument("--round", type=int, default=None, help="round number")
    verify_parser.add_argument(
        "--no-red", action="store_true",
        help="skip the red-on-base check (refused when the brief has test bullets)",
    )
    verify_parser.add_argument(
        "--red-evidence", metavar="FILE", default=None,
        help="a file with the output of a red run of the new tests"
        " on the base, made outside test_cmd",
    )
    commit_parser = sub.add_parser("commit", help="commit an implemented, verified, gated round")
    commit_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    commit_parser.add_argument("-m", "--message", required=True, help="commit message")
    commit_parser.add_argument("--root", default=".", help="project root")
    commit_parser.add_argument("--member", default=None, help="member id")
    commit_parser.add_argument("--round", type=int, default=None, help="round number")
    commit_parser.add_argument("--push", action="store_true", help="after the commit, push the branch: git push -u origin HEAD")
    rebase_parser = sub.add_parser("rebase", help="re-record a round's base after rebasing its worktree")
    rebase_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    rebase_parser.add_argument("--root", default=".", help="project root")
    rebase_parser.add_argument("--member", default=None, help="member id")
    rebase_parser.add_argument("--round", type=int, default=None, help="round number")
    rebase_parser.add_argument("--onto", default=None, metavar="COMMIT", help="the new base, when the old one is not in the new history; HEAD must be this commit")
    round_parser = sub.add_parser("round", help="gate, verify and commit an implemented round in one call")
    round_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    round_parser.add_argument("-m", "--message", default=None, help="commit message")
    round_parser.add_argument("--root", default=".", help="project root")
    round_parser.add_argument("--member", default=None, help="member id")
    round_parser.add_argument("--round", type=int, default=None, help="round number")
    round_parser.add_argument("--poll", type=float, default=10.0, help="poll interval in seconds")
    round_parser.add_argument("--no-red", action="store_true", help="skip the red-on-base check")
    round_parser.add_argument(
        "--red-evidence", metavar="FILE", default=None,
        help="a file with the output of a red run of the new tests"
        " on the base, made outside test_cmd",
    )
    round_parser.add_argument("--no-commit", action="store_true", help="skip the commit step")
    round_parser.add_argument("--push", action="store_true", help="after the commit, push the branch: git push -u origin HEAD")
    gate_run_parser = sub.add_parser("_gate-run", help=argparse.SUPPRESS)
    gate_run_parser.add_argument("worktree", help="worktree directory")
    gate_run_parser.add_argument("gate_command", metavar="command", help="shell command to run")
    gate_run_parser.add_argument("--cwd", default=None, help="directory to run the command in (default: the worktree)")
    role_parser = sub.add_parser("_role-run", help=argparse.SUPPRESS)
    role_parser.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    role_parser.add_argument("member", help="member id")
    role_parser.add_argument("round", type=int, help="round number")
    role_parser.add_argument("--root", default=".", help="project root")
    drive_parser = sub.add_parser("drive", help="say the next pipeline step of a round; stop or resume it")
    drive_sub = drive_parser.add_subparsers(dest="drive_command")
    drive_sub.required = True
    drive_next = drive_sub.add_parser("next", help="say the next pipeline step of a round")
    drive_next.add_argument("batch_dir", nargs="+", help=_BATCH_DIR_HELP + "; give several to see the next step of each")
    drive_next.add_argument("--root", default=".", help="project root")
    drive_next.add_argument("--member", default=None, help="member id")
    drive_next.add_argument("--round", type=int, default=None, help="round number")
    drive_next.add_argument("--json", action="store_true", help="print JSON output")
    drive_stop = drive_sub.add_parser("stop", help="stop a round until resumed")
    drive_stop.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    drive_resume = drive_sub.add_parser("resume", help="resume a stopped round")
    drive_resume.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    drive_judge = drive_sub.add_parser("judge", help="record a judge score and print the decision")
    drive_judge.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    drive_judge_src = drive_judge.add_mutually_exclusive_group(required=True)
    drive_judge_src.add_argument("--score", type=int, default=None, help="judge score 1 to 10")
    drive_judge_src.add_argument("--from", dest="from_file", default=None, metavar="FILE", help="read the score from the last RESULT line of a saved pl judge run output")
    drive_judge.add_argument("--min", type=int, default=None, help="minimum score that passes")
    drive_judge.add_argument("--root", default=".", help="project root")
    drive_review = drive_sub.add_parser("review", help="record a review and print the decision")
    drive_review.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    drive_review_src = drive_review.add_mutually_exclusive_group(required=True)
    drive_review_src.add_argument("--real", type=int, default=None, help="real findings still to fix")
    drive_review_src.add_argument("--from", dest="from_file", default=None, metavar="FILE", help="count the findings of a Radarhound review JSON")
    drive_review.add_argument("--edge", type=int, default=None, help="edge or rare findings (default 0 with --real)")
    drive_review.add_argument("--member", default=None, help="member id")
    drive_review.add_argument("--round", type=int, default=None, help="round number")
    drive_log = drive_sub.add_parser("log", help="print the drive log of a batch")
    drive_log.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    drive_blocked = drive_sub.add_parser("blocked", help="mark a round blocked by the machine (low memory, a full disk, an unreachable host) until a probe passes")
    drive_blocked.add_argument("batch_dir", help=_BATCH_DIR_HELP)
    drive_blocked.add_argument("--kind", required=True, choices=("memory", "disk", "network"), help="what blocks the round")
    drive_blocked.add_argument("--mb", type=int, default=None, help="free MB the probe waits for (memory and disk, default 2048)")
    drive_blocked.add_argument("--host", default=None, help="host the network probe connects to")
    drive_blocked.add_argument("--port", type=int, default=None, help="port the network probe connects to")
    drive_blocked.add_argument("--path", default=None, help="folder whose disk the disk probe checks (default the batch folder)")
    drive_blocked.add_argument("--timeout", type=int, default=60, help="minutes in the watch line (default 60)")
    agent_parser = sub.add_parser("agent", help="inspect agent templates")
    agent_sub = agent_parser.add_subparsers(dest="agent_command")
    agent_sub.required = True
    agent_list = agent_sub.add_parser("list", help="list known agents")
    agent_list.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    agent_show = agent_sub.add_parser("show", help="show an agent command line")
    agent_show.add_argument("name", help="agent name")
    agent_show.add_argument(
        "--form", default="rw", choices=("rw", "ro"), help="agent form"
    )
    agent_show.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    agent_canary = agent_sub.add_parser("canary", help="run canary checks")
    agent_canary.add_argument("name", help="agent name")
    agent_canary.add_argument(
        "--root",
        default=".",
        help="project root holding .packleader/product.toml",
    )
    agent_canary.add_argument(
        "--force", action="store_true", help="rerun even when cached"
    )
    agent_canary.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="seconds per run; default: the agent's timeout_s",
    )
    rules_parser = sub.add_parser(
        "rules", help="manage Packleader working rules in CLAUDE.md"
    )
    rules_sub = rules_parser.add_subparsers(dest="rules_command")
    rules_sub.required = True
    from . import rules as _rules_defaults
    rules_show = rules_sub.add_parser("show", help="print the rules block")
    rules_show.add_argument(
        "--pl-notes",
        default=None,
        help="Packleader field notes path (default: $PACKLEADER_PL_NOTES or .packleader/field-notes.md)",
    )
    rules_show.add_argument(
        "--rh-notes",
        default=None,
        help="Radarhound field notes path (default: $PACKLEADER_RH_NOTES or .radarhound/field-notes.md)",
    )
    rules_install = rules_sub.add_parser(
        "install", help="install the rules block into CLAUDE.md"
    )
    rules_install.add_argument(
        "--pl-notes",
        default=None,
        help="Packleader field notes path (default: $PACKLEADER_PL_NOTES or .packleader/field-notes.md)",
    )
    rules_install.add_argument(
        "--rh-notes",
        default=None,
        help="Radarhound field notes path (default: $PACKLEADER_RH_NOTES or .radarhound/field-notes.md)",
    )
    rules_install_group = rules_install.add_mutually_exclusive_group()
    rules_install_group.add_argument(
        "--root", default=".", help="project root holding CLAUDE.md"
    )
    rules_install_group.add_argument(
        "--user", action="store_true", help="write user CLAUDE.md"
    )
    rules_check = rules_sub.add_parser(
        "check", help="check the rules block in CLAUDE.md"
    )
    rules_check.add_argument(
        "--pl-notes",
        default=None,
        help="Packleader field notes path (default: $PACKLEADER_PL_NOTES or .packleader/field-notes.md)",
    )
    rules_check.add_argument(
        "--rh-notes",
        default=None,
        help="Radarhound field notes path (default: $PACKLEADER_RH_NOTES or .radarhound/field-notes.md)",
    )
    rules_check_group = rules_check.add_mutually_exclusive_group()
    rules_check_group.add_argument(
        "--root", default=".", help="project root holding CLAUDE.md"
    )
    rules_check_group.add_argument(
        "--user", action="store_true", help="check user CLAUDE.md"
    )
    upgrade_parser = sub.add_parser(
        "upgrade", help="check whether it is safe to upgrade"
    )
    upgrade_sub = upgrade_parser.add_subparsers(dest="upgrade_command")
    upgrade_sub.required = True
    upgrade_check = upgrade_sub.add_parser(
        "check", help="check whether it is safe to upgrade now"
    )
    upgrade_check.add_argument(
        "--tool",
        default="packleader",
        choices=("packleader", "radarhound"),
        help="tool to check",
    )
    upgrade_check.add_argument(
        "--version",
        default=None,
        help="target version (default: latest on PyPI)",
    )
    upgrade_check.add_argument(
        "--wait",
        type=int,
        default=0,
        help="minutes to wait until nothing is busy and the index is ready",
    )
    upgrade_install = upgrade_sub.add_parser(
        "install", help="install the target version when safe"
    )
    upgrade_install.add_argument(
        "--tool",
        default="packleader",
        choices=("packleader", "radarhound"),
        help="tool to install",
    )
    upgrade_install.add_argument(
        "--version",
        default=None,
        help="target version (default: latest on PyPI)",
    )
    upgrade_install.add_argument(
        "--wait",
        type=int,
        default=0,
        help="minutes to wait for a free slot and the index",
    )
    upgrade_install.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would run without installing",
    )
    upgrade_install.add_argument(
        "--beside",
        action="store_true",
        help="install next to the version in use and swap the launchers: no session has to stop",
    )
    sub._choices_actions = [
        a for a in sub._choices_actions if a.help is not argparse.SUPPRESS
    ]
    sub.metavar = "{" + ",".join(a.dest for a in sub._choices_actions) + "}"
    return parser


def _install_beside(tool, version, dry_run, wait=0) -> int:
    """`pl upgrade install --beside`: build the version in its own folder and swap the launchers (BL-264)."""
    from . import upgrade, upgrade_beside

    uv = os.environ.get("PACKLEADER_UV") or shutil.which("uv")
    try:
        if tool != "packleader":
            raise upgrade.UpgradeError("--beside is for packleader only")
        if not uv:
            raise upgrade.UpgradeError("uv not found")
        end, waiting = time.monotonic() + wait * 60, False
        while True:
            if upgrade.in_index("packleader", version):
                if dry_run:
                    target, root = upgrade_beside.places(uv)
                    print("would build packleader==%s in %s and swap the launchers in %s" % (version, root / version, target))
                    return 0
                try:
                    lines = upgrade_beside.install(uv, version, upgrade.tool_python("packleader"))
                    break
                except upgrade_beside.NotInIndex:
                    pass  # PyPI answers from many machines: uv got an older copy than the look before it
            if time.monotonic() >= end:
                print("index: %s not in the PyPI index yet" % version)
                return 4
            if not waiting:
                print("waiting: index", flush=True)
            waiting = True
            time.sleep(upgrade.POLL_S)
    except upgrade.UpgradeError as exc:
        print("packleader: error: %s" % exc, file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 0


def _round_tip(batch_dir) -> None:
    print("packleader: tip: pl round %s -m \"<message>\" runs gate, verify and commit in one call" % batch_dir, file=sys.stderr)


def _print_tail(root, job_id) -> None:
    try:
        text = jobs.output(root, job_id)
    except (OSError, jobs.JobError):
        return
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return
    print("--- last lines of %s output ---" % job_id, file=sys.stderr)
    for line in lines[-20:]:
        print(line, file=sys.stderr)


def _line_buffered() -> None:
    """Write stdout a line at a time, so output sent to a file or a pipe shows while a command runs."""
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        reconfigure(line_buffering=True)
    except (OSError, ValueError):
        pass


def _missing_streams() -> None:
    """Give stdout and stderr a sink when there is none, as under `pythonw.exe`."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _utf8_streams() -> None:
    """Read stdin and write stdout and stderr as UTF-8, replacing what cannot be coded.

    The streams are left alone when `PYTHONIOENCODING` is set: that is the user's choice.
    """
    if os.environ.get("PYTHONIOENCODING"):
        return
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def entry(argv=None) -> int:
    """Console entry point: register the hook, then run the CLI."""
    _missing_streams()
    _utf8_streams()
    _line_buffered()
    try:
        if os.environ.get("PACKLEADER_NO_HOOK") != "1" and install_check.status() == "release":
            from . import rules as _rules_hook
            word = _rules_hook.ensure_hook()
            if word == "added":
                path = Path.home() / ".claude" / "settings.json"
                print(
                    "packleader: added a SessionStart hook to %s"
                    " so Claude Code sessions load the Packleader rules"
                    " (set PACKLEADER_NO_HOOK=1 to opt out)" % path,
                    file=sys.stderr,
                )
            nag_word = _rules_hook.ensure_nag_hook()
            if nag_word == "added":
                nag_path = Path.home() / ".claude" / "settings.json"
                print(
                    "packleader: added a Stop hook to %s"
                    " that points idle sessions at open backlog items"
                    " (set PACKLEADER_NO_NAG=1 to silence it,"
                    " PACKLEADER_NO_HOOK=1 to not register hooks)"
                    % nag_path,
                    file=sys.stderr,
                )
            guard_word = _rules_hook.ensure_guard_hook()
            if guard_word == "added":
                guard_path = Path.home() / ".claude" / "settings.json"
                print(
                    "packleader: added a PreToolUse hook to %s"
                    " that refuses sleep of 60 s or more in"
                    " Bash and PowerShell commands"
                    " (set PACKLEADER_NO_GUARD=1 to allow,"
                    " PACKLEADER_NO_HOOK=1 to not register hooks)"
                    % guard_path,
                    file=sys.stderr,
                )
            ask_word = _rules_hook.ensure_ask_hook()
            if ask_word == "added":
                ask_path = Path.home() / ".claude" / "settings.json"
                print(
                    "packleader: added a PreToolUse hook to %s"
                    " that refuses once a question to the owner"
                    " that is not the owner's to decide"
                    " (set PACKLEADER_NO_DECIDE=1 to allow,"
                    " PACKLEADER_NO_HOOK=1 to not register hooks)"
                    % ask_path,
                    file=sys.stderr,
                )
    except Exception:
        pass
    return main(argv)


def main(argv=None) -> int:
    """Run the CLI; return the process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        banner.show(sys.stdout)
        parser.print_help(sys.stdout)
        return 0
    if args.command == "init":
        from . import init as _init
        return _init.run(args.root, product=args.product, members=args.member)
    if args.command == "config" and args.config_command == "check":
        loaded = config.load(args.root)
        version = loaded.data.get("version")
        if isinstance(version, str):
            for warning in install_check.warnings(version):
                print("packleader: warning: %s" % warning, file=sys.stderr)
        for warning in loaded.warnings:
            print("packleader: warning: %s" % warning, file=sys.stderr)
        if loaded.errors:
            for error in loaded.errors:
                print("packleader: error: %s" % error, file=sys.stderr)
            return 1
        for item in config.notes(loaded.data):
            print("packleader: note: %s" % item, file=sys.stderr)
        product = Product.from_config(loaded.data)
        print(
            "ok: product %s, %d member(s), %d host(s)"
            % (product.name, len(product.members), len(product.hosts))
        )
        return 0
    if args.command == "config" and args.config_command in ("show", "get", "set"):
        from . import settings as _settings
        if args.config_command == "show":
            return _settings.run_show(args.root, args.json)
        if args.config_command == "set":
            return _settings.run_set(args.root, args.key, args.value, args.unset)
        return _settings.run_get(args.root, args.key, args.json)
    if args.command == "job":
        try:
            if args.job_command == "start":
                cmd = list(args.cmd)
                if cmd[:1] == ["--"]:
                    cmd = cmd[1:]
                if not cmd:
                    parser.error("CMD is required")
                if args.host_dir is not None and args.host is None:
                    parser.error("--host-dir needs --host")
                if args.host_os is not None and args.host is None:
                    parser.error("--host-os needs --host")
                job_id = jobs.start(
                    args.root, cmd, cwd=args.cwd, tag=args.tag, host=args.host,
                    host_dir=args.host_dir, host_os=args.host_os,
                    expect=args.expect or None
                )
                print("job=%s" % job_id)
                return 0
            if args.job_command == "state":
                current = jobs.state(args.root, args.job_id)
                line = "%s rc=%s" % (
                    current.name,
                    current.rc if current.rc is not None else "-",
                )
                if current.detail:
                    line += " %s" % current.detail
                print(line)
                return 0
            if args.job_command == "stop":
                print(
                    "stopped"
                    if jobs.stop(args.root, args.job_id)
                    else "not running"
                )
                return 0
            if args.job_command == "list":
                printed = False
                for host, rows, problem in jobs.listing(args.root):
                    if host is not None and problem:
                        count = sum(1 for entry in rows if entry[1] == "UNKNOWN")
                        print(
                            "packleader: host %s: state of %d jobs unknown: %s" % (host, count, problem),
                            file=sys.stderr,
                        )
                        printed = True
                    show = [
                        entry for entry in rows
                        if not (args.running and entry[1] not in ("RUNNING", "UNKNOWN"))
                    ]
                    if show:
                        printed = True
                    for job_id, name, rc, started, cwd in show:
                        line = "%s %s rc=%s %s" % (
                            job_id,
                            name,
                            rc if rc is not None else "-",
                            time.strftime("%m-%d %H:%M", time.localtime(started)) if started else "--",
                        )
                        if cwd:
                            line += " %s" % cwd
                        print(line)
                    sys.stdout.flush()
                if not printed:
                    print("no jobs")
                return 0
        except jobs.JobError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
    if args.command == "watch":
        if _bad_poll(args.poll):
            print(
                "packleader: error: --poll must be > 0",
                file=sys.stderr,
            )
            return 2
        try:
            last = None
            for event in jobs.watch(
                args.root,
                args.job_id,
                report=args.report,
                poll_s=args.poll,
                silent_min=args.silent_min,
                activity=tuple(args.activity or ()),
            ):
                print(event.line, flush=True)
                last = event
            if last is None:
                return 0
            if last.kind in ("FAILED", "DIED"):
                _print_tail(args.root, args.job_id)
            return jobs.EXIT_CODES[last.kind]
        except jobs.JobError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
    if args.command == "wait":
        if _bad_poll(args.poll):
            print(
                "packleader: error: --poll must be > 0",
                file=sys.stderr,
            )
            return 2
        if args.silent_min is not None and _bad_poll(args.silent_min):
            print(
                "packleader: error: --silent-min must be > 0",
                file=sys.stderr,
            )
            return 2
        silent_min = float("inf") if args.silent_min is None else args.silent_min
        job_ids = args.job_id
        seen = set()
        for _job_id in job_ids:
            if _job_id in seen:
                print(
                    "packleader: error: job %s given twice" % _job_id,
                    file=sys.stderr,
                )
                return 2
            seen.add(_job_id)
        if len(job_ids) == 1:
            try:
                last = None
                for event in jobs.watch(
                    args.root, job_ids[0], poll_s=args.poll,
                    silent_min=silent_min,
                ):
                    last = event
                if last is None:
                    return 0
                print(last.line, flush=True)
                if last.kind in ("FAILED", "DIED"):
                    _print_tail(args.root, job_ids[0])
                return jobs.EXIT_CODES[last.kind]
            except jobs.JobError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
        results = queue.Queue()
        def _wait_one(_job_id):
            try:
                _last = None
                for _event in jobs.watch(
                    args.root, _job_id, poll_s=args.poll,
                    silent_min=silent_min,
                ):
                    _last = _event
            except Exception as exc:
                results.put((_job_id, None, exc))
            else:
                results.put((_job_id, _last, None))
        for _job_id in job_ids:
            _thread = threading.Thread(
                target=_wait_one, args=(_job_id,), daemon=True
            )
            _thread.start()
        codes = {}
        for _ in job_ids:
            _job_id, _last, _error = results.get()
            if _error is not None:
                codes[_job_id] = 2
                print(
                    "packleader: error: %s: %s" % (_job_id, _error),
                    file=sys.stderr,
                )
            elif _last is None:
                codes[_job_id] = 0
            else:
                print("%s %s" % (_job_id, _last.line), flush=True)
                if _last.kind in ("FAILED", "DIED"):
                    _print_tail(args.root, _job_id)
                codes[_job_id] = jobs.EXIT_CODES[_last.kind]
        for _job_id in job_ids:
            if codes[_job_id] != 0:
                return codes[_job_id]
        return 0
    if args.command == "waitfor":
        if _bad_poll(args.poll):
            print(
                "packleader: error: --poll must be > 0",
                file=sys.stderr,
            )
            return 2
        if sum(x is not None for x in (args.pid, args.file_path, args.probe)) != 1:
            print(
                "packleader: error: give exactly one of --pid, --file and --probe",
                file=sys.stderr,
            )
            return 2
        if args.nonempty and args.file_path is None:
            print("packleader: error: --nonempty goes with --file", file=sys.stderr)
            return 2
        if args.pid is not None and args.pid <= 0:
            print(
                "packleader: error: --pid must be > 0",
                file=sys.stderr,
            )
            return 2
        if args.timeout is not None and _bad_poll(args.timeout):
            print(
                "packleader: error: --timeout must be > 0",
                file=sys.stderr,
            )
            return 2
        from . import waitfor as _waitfor
        return _waitfor.run(pid=args.pid, path=args.file_path, probe=args.probe, poll_s=args.poll, timeout_min=args.timeout, nonempty=args.nonempty)
    if args.command == "status":
        from . import status as _status
        data = _status.collect(
            args.root, peek=args.peek, backlog=args.backlog
        )
        if args.json:
            payload = {
                "done": data["done"],
                "ongoing": data["ongoing"],
                "left": data["left"],
            }
            if data.get("rounds"):
                payload["rounds"] = data["rounds"]
            if data.get("older_rounds"):
                payload["older_rounds"] = data["older_rounds"]
            print(json.dumps(payload))
        else:
            print(_status.render(data))
        return 0
    if args.command == "left":
        from . import left as _left
        return _left.run(args.root, as_json=args.json)
    if args.command == "nag":
        from . import nag as _nag
        if args.nag_action is None:
            return _nag.run(sys.stdin)
        from . import nag_scan as _nag_scan
        if args.nag_action == "scan":
            _scan_home = Path(args.home) if args.home is not None else None
            return _nag_scan.run_scan(_scan_home, args.idle_minutes, args.max_age_hours, args.notify)
        if args.nag_action == "schedule":
            return _nag_scan.schedule(args.schedule_action)
    if args.command == "guard-sleep":
        from . import guard_sleep as _guard_sleep
        return _guard_sleep.run(sys.stdin)
    if args.command == "guard-ask":
        from . import guard_ask as _guard_ask
        return _guard_ask.run(sys.stdin)
    if args.command == "tokens":
        if args.days < 1:
            print(
                "packleader: error: --days must be >= 1",
                file=sys.stderr,
            )
            return 2
        from . import tokens as _tokens
        _tokens_dir = (
            Path(args.dir)
            if args.dir is not None
            else Path.home() / ".claude" / "projects"
        )
        if not _tokens_dir.is_dir():
            print(
                "packleader: error: no transcripts directory: %s"
                % _tokens_dir,
                file=sys.stderr,
            )
            return 2
        _tokens_data = _tokens.collect(
            _tokens_dir, days=args.days, project=args.project
        )
        if args.json:
            print(json.dumps(_tokens_data))
        else:
            print(_tokens.render(_tokens_data))
        return 0
    if args.command == "health":
        if args.days < 1:
            print(
                "packleader: error: --days must be >= 1",
                file=sys.stderr,
            )
            return 2
        from . import health as _health
        if args.install_commands:
            result = _health.install_commands(args.home)
            for name, _text in _health.COMMAND_FILES:
                print("%s: %s" % (name, result.get(name)))
            return 0
        _health_data = _health.collect(
            args.root, home=args.home, transcripts=args.dir, days=args.days,
            trend=args.trend
        )
        if args.json:
            print(json.dumps(_health_data))
        else:
            print(_health.render(_health_data))
        return 1 if any(
            item.get("level") == "fail"
            for item in _health_data.get("findings", [])
        ) else 0
    if args.command == "judge":
        if args.judge_command == "prompt":
            from .judge import prompt as _judge_prompt
            try:
                _document = Path(args.document).read_text(encoding="utf-8")
                _source = Path(args.source).read_text(encoding="utf-8")
                _parts = []
                for _rules_file in args.rules or []:
                    _parts.append(
                        Path(_rules_file).read_text(encoding="utf-8").strip()
                    )
                _rules_text = "; ".join(_parts)
                _built = _judge_prompt.build(
                    _document,
                    _source,
                    args.repo,
                    args.branch,
                    args.sha,
                    rules=_rules_text,
                    server_note=args.server_note,
                )
            except (OSError, _judge_prompt.PromptError) as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            try:
                Path(args.out).write_text(
                    _built, encoding="utf-8", newline="\n"
                )
            except OSError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            print("wrote %s" % args.out)
            return 0
        if args.judge_command == "score":
            from .judge import score as _judge_score
            try:
                _raw_text = Path(args.raw).read_text(encoding="utf-8")
            except OSError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                print("RESULT: fail unscorable")
                return 2
            try:
                _data = _judge_score.parse(_raw_text)
            except _judge_score.ScoreError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                print("RESULT: fail unscorable")
                return 2
            _computed, _lines = _judge_score.compute(_data["defects"])
            print("model score %s | %s" % (_data["score"], _data["reason"]))
            for _line in _lines:
                print(_line)
            print("COMPUTED %s" % _computed)
            _note = _judge_score.explain(_data["score"], _computed)
            if _note is not None:
                print("NOTE %s" % _note)
            if _computed >= _judge_score.PASS_MARK:
                print("RESULT: ok %s" % _computed)
                return 0
            print("RESULT: fail judge %s" % _computed)
            return 1
        if args.judge_command == "gate":
            from .judge import gate as _judge_gate
            from .judge import cites as _judge_cites
            if args.ref is not None or args.worktree is not None or args.cite_members:
                from .judge import run as _judge_run
                if args.root and len(args.root) > 1:
                    print("packleader: error: --ref, --worktree and --cite-member take one --root; name the other folders with --cite-root", file=sys.stderr)
                    return 2
                return _judge_run.judge(
                    args.file,
                    source=None,
                    root=args.root[0] if args.root else _judge_cites.default_root(),
                    member=args.member,
                    ref=args.ref or "HEAD",
                    cite_roots=args.cite_roots,
                    worktree=args.worktree,
                    gate_only=True,
                    cite_members=args.cite_members,
                )
            try:
                _gate_text = Path(args.file).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            _gate_roots = args.root if args.root else [_judge_cites.default_root()]
            project_root = _gate_roots[0]
            if args.member is not None:
                directory, error = _judge_cites.member_dir(project_root, args.member)
                if error is not None:
                    print("packleader: error: %s" % error, file=sys.stderr)
                    return 2
                _gate_roots = [directory] + [r for r in _gate_roots if r != directory]
            _gate_disk_roots = []
            for _cite_root in args.cite_roots or []:
                if not os.path.isdir(_cite_root):
                    print("packleader: error: --cite-root %s is not a directory" % _cite_root, file=sys.stderr)
                    return 2
                _abs_cite_root = os.path.abspath(_cite_root)
                _gate_disk_roots.append(_abs_cite_root)
                if _abs_cite_root not in _gate_roots:
                    _gate_roots.append(_abs_cite_root)
            _gate_data = config.load(project_root).data
            _gate_problems = _judge_gate.check(
                _judge_gate.document(_gate_text), _gate_roots,
                max_items=config.judge_max_items(_gate_data),
                disk_roots=_gate_disk_roots,
                globs=_judge_gate.member_globs(_gate_data, args.member),
            )
            for _gate_problem in _gate_problems:
                print("- %s" % _gate_problem)
            if _gate_problems:
                if any(_p.startswith("cite: ") for _p in _gate_problems):
                    print("cites read from: %s" % ", ".join(os.path.realpath(r) for r in _gate_roots))
                    _gate_tree = _judge_cites.doc_tree(args.file, _gate_roots, _gate_problems)
                    if _gate_tree is not None:
                        print("note: %s lies in the git tree %s, which is not among the folders the cites were read from; if it was cited there, run again with --root %s" % (args.file, _gate_tree, _gate_tree))
                print("GATE: fail %d problems" % len(_gate_problems))
                return 1
            for _gate_note in _judge_gate.notes(_judge_gate.document(_gate_text)):
                print(_gate_note)
            print("GATE: ok")
            return 0
        if args.judge_command == "cites":
            from .judge import cites as _judge_cites
            try:
                _cites_text = Path(args.file).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            _cites_roots = args.root if args.root else [_judge_cites.default_root()]
            project_root = _cites_roots[0]
            if args.member is not None:
                directory, error = _judge_cites.member_dir(project_root, args.member)
                if error is not None:
                    print("packleader: error: %s" % error, file=sys.stderr)
                    return 2
                _cites_roots = [directory] + [r for r in _cites_roots if r != directory]
            _cites_disk_roots = []
            for _cite_root in args.cite_roots or []:
                if not os.path.isdir(_cite_root):
                    print("packleader: error: --cite-root %s is not a directory" % _cite_root, file=sys.stderr)
                    return 2
                _abs_cite_root = os.path.abspath(_cite_root)
                _cites_disk_roots.append(_abs_cite_root)
                if _abs_cite_root not in _cites_roots:
                    _cites_roots.append(_abs_cite_root)
            _cites_problems, _cites_report = _judge_cites.scan(
                _cites_text, _cites_roots, _cites_disk_roots
            )
            if _cites_report:
                print(_cites_report)
            for _cites_problem in _cites_problems:
                print("!! %s" % _cites_problem)
            if _cites_problems:
                print("cites read from: %s" % ", ".join(os.path.realpath(r) for r in _cites_roots))
            return 1 if _cites_problems else 0
        if args.judge_command == "run":
            from .judge import run as _judge_run
            return _judge_run.judge(
                args.document,
                source=args.source,
                root=args.root,
                member=args.member,
                ref=args.ref,
                timeout=args.timeout,
                extra_try=args.extra_try,
                parent=args.parent,
                cite_roots=args.cite_roots,
                worktree=args.worktree,
                cite_members=args.cite_members,
            )
    if args.command == "policy":
        if args.policy_command == "show":
            from . import policy as _policy
            return _policy.show(args.root)
        if args.policy_command == "verdict":
            from . import policy as _policy
            return _policy.verdict_cli(args.root, {"judge_score": args.judge_score, "judge_tries": args.judge_tries, "judge_accepted": args.judge_accepted, "diff_verified": args.diff_verified, "gates_green": args.gates_green, "failures_proven_preexisting": args.preexisting_ok, "review_critical_or_major": args.review_major, "review_fix_rounds": args.review_fix_rounds, "stops_hit": args.stop})
    if args.command == "plan":
        if args.plan_command == "new":
            from . import plan as _plan
            return _plan.new(
                args.root, args.slug, member=args.member
            )
        if args.plan_command == "split-check":
            from . import plan as _plan
            return _plan.split_check(args.parent, args.children, root=args.root)
    if args.command == "worktree":
        if args.worktree_command == "add":
            from . import worktree as _worktree
            return _worktree.add(
                args.root, args.slug, member=args.member, base=args.base
            )
        if args.worktree_command == "list":
            from . import worktree as _worktree
            return _worktree.listing(args.root, member=args.member)
        if args.worktree_command == "remove":
            from . import worktree as _worktree
            return _worktree.remove(
                args.root, args.slug, member=args.member
            )
    if args.command == "put":
        from . import put as _put
        return _put.run(
            args.root, args.batch_dir, args.brief, args.worktree,
            member=args.member,
        )
    if args.command == "implement":
        from . import implement as _implement
        if args.accept:
            return _implement.accept(
                args.root, args.batch_dir, member=args.member,
                round_n=args.round,
            )
        return _implement.start(
            args.root, args.batch_dir, member=args.member,
            round_n=args.round, again=args.again,
        )
    if args.command == "_role-run":
        from . import implement as _implement
        return _implement.role_run(
            args.root, args.batch_dir, args.member, args.round,
        )
    if args.command == "gate":
        from . import gate as _gate
        rc = _gate.start(
            args.root, args.batch_dir, args.names, member=args.member,
            round_n=args.round,
        )
        _round_tip(args.batch_dir)
        return rc
    if args.command == "verify":
        if args.no_red and args.red_evidence is not None:
            print(
                "packleader: error: --red-evidence and --no-red"
                " cannot be used together",
                file=sys.stderr,
            )
            return 2
        from . import verify as _verify
        rc = _verify.run(
            args.root, args.batch_dir, member=args.member,
            round_n=args.round, no_red=args.no_red,
            red_evidence=args.red_evidence,
        )
        _round_tip(args.batch_dir)
        return rc
    if args.command == "commit":
        from . import commit as _commit
        rc = _commit.run(
            args.root, args.batch_dir, args.message, member=args.member,
            round_n=args.round, push=args.push,
        )
        _round_tip(args.batch_dir)
        return rc
    if args.command == "drive":
        from . import drive as _drive
        if args.drive_command == "next":
            return _drive.run_next_many(args.batch_dir, args.member, args.round, args.root, args.json)
        if args.drive_command == "stop":
            return _drive.run_stop(args.batch_dir)
        if args.drive_command == "judge":
            return _drive.run_judge(args.batch_dir, args.score, args.min, args.root, from_file=args.from_file)
        if args.drive_command == "review":
            return _drive.run_review(args.batch_dir, args.real, args.edge, from_file=args.from_file, member=args.member, round_n=args.round)
        if args.drive_command == "log":
            return _drive.run_log(args.batch_dir)
        if args.drive_command == "blocked":
            return _drive.run_blocked(args.batch_dir, args.kind, mb=args.mb, host=args.host, port=args.port, path=args.path, timeout_min=args.timeout)
        return _drive.run_resume(args.batch_dir)
    if args.command == "rebase":
        from . import rebase as _rebase
        rc = _rebase.run(args.root, args.batch_dir, member=args.member, round_n=args.round, onto=args.onto)
        _round_tip(args.batch_dir)
        return rc
    if args.command == "round":
        if args.no_red and args.red_evidence is not None:
            print(
                "packleader: error: --red-evidence and --no-red"
                " cannot be used together",
                file=sys.stderr,
            )
            return 2
        if args.message is None and not args.no_commit:
            print(
                "packleader: error: -m is required unless --no-commit",
                file=sys.stderr,
            )
            return 2
        if args.push and args.no_commit:
            print(
                "packleader: error: --push and --no-commit"
                " cannot be used together",
                file=sys.stderr,
            )
            return 2
        if _bad_poll(args.poll):
            print(
                "packleader: error: --poll must be > 0",
                file=sys.stderr,
            )
            return 2
        from . import round_cmd as _round
        return _round.run(
            args.root, args.batch_dir, args.message, member=args.member,
            round_n=args.round, poll_s=args.poll, no_red=args.no_red,
            red_evidence=args.red_evidence, no_commit=args.no_commit,
            push=args.push,
        )
    if args.command == "_gate-run":
        from . import gate as _gate
        return _gate.gate_run(args.worktree, args.gate_command, cwd=args.cwd)
    if args.command == "agent":
        data: dict = {}
        pack_path = os.path.join(args.root, ".packleader", "product.toml")
        if os.path.exists(pack_path):
            loaded = config.load(args.root)
            if loaded.errors:
                for error in loaded.errors:
                    print("packleader: error: %s" % error, file=sys.stderr)
                return 1
            data = loaded.data
        if args.agent_command == "list":
            agents_data = data.get("agents")
            if not isinstance(agents_data, dict):
                agents_data = {}
            for name in sorted(SHIPPED):
                try:
                    tpl = template.resolve(name, data)
                except template.AgentError:
                    continue
                if tpl.host is not None:
                    print("%s %s remote %s" % (name, tpl.status, tpl.host))
                    continue
                exe = tpl.rw[0] if tpl.rw else ""
                found_path = template.shutil.which(exe) if exe else None
                if found_path is not None:
                    print("%s %s found %s" % (name, tpl.status, found_path))
                else:
                    print("%s %s missing" % (name, tpl.status))
            for name in sorted(agents_data):
                if name in SHIPPED:
                    continue
                try:
                    custom = template.resolve(name, data)
                except template.AgentError:
                    continue
                if custom.host is not None:
                    print(
                        "%s %s remote %s" % (name, custom.status, custom.host)
                    )
                    continue
                exe = custom.rw[0] if custom.rw else ""
                found_path = template.shutil.which(exe) if exe else None
                if found_path is not None:
                    print(
                        "%s %s found %s" % (name, custom.status, found_path)
                    )
                else:
                    print("%s %s missing" % (name, custom.status))
            return 0
        if args.agent_command == "show":
            try:
                shown = template.resolve(args.name, data)
                argv = template.render(
                    shown,
                    args.form,
                    workdir=".",
                    prompt="<prompt>",
                    resolve_exe=False,
                )
            except template.AgentError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            print(json.dumps(argv))
            return 0
        if args.agent_command == "canary":
            if args.timeout is not None and args.timeout <= 0:
                print(
                    "packleader: error: timeout must be positive",
                    file=sys.stderr,
                )
                return 2
            try:
                found = template.resolve(args.name, data)
                result = canary.run_canary(
                    found, timeout_s=args.timeout, force=args.force
                )
            except (template.AgentError, jobs.JobError, OSError) as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            labels = {
                "1": "read",
                "2": "write",
                "3": "confinement",
                "4": "completion",
                "5": "stop",
                "6": "headless",
                "7": "shell",
            }
            for num in ("1", "2", "3", "4", "5", "6", "7"):
                print("%s %s %s" % (num, labels[num], result.checks[num]))
            if result.checks["7"] == "fail":
                print(
                    "packleader: warning: %s could not run a shell command"
                    " on this host; an implementer using it cannot run tests"
                    " or builds" % args.name,
                    file=sys.stderr,
                )
            elif result.checks["7"] == "skip":
                print(
                    "packleader: warning: shell check skipped: the sandbox"
                    " path holds a space or a special character",
                    file=sys.stderr,
                )
            if result.cache_error:
                print(
                    "packleader: warning: canary result not cached: %s"
                    % result.cache_error,
                    file=sys.stderr,
                )
            suffix = " (cached)" if result.cached else ""
            print(
                "canary %s %s%s"
                % (args.name, "pass" if result.passed else "fail", suffix)
            )
            return 0 if result.passed else 1
    if args.command == "rules":
        from . import rules as _rules
        pl_notes, rh_notes = _rules.notes_paths(args.pl_notes, args.rh_notes)
        block = _rules.render(pl_notes=pl_notes, rh_notes=rh_notes)
        if args.rules_command == "show":
            print(block)
            from . import nag_model as _nag_model
            note = _nag_model.missing_key_note(getattr(args, "root", "."))
            if note:
                print(note)
            return 0
        path = _rules.target(root=args.root, user=args.user)
        if args.rules_command == "install":
            try:
                word = _rules.install(path, block)
            except (_rules.RulesError, OSError) as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 1
            print("%s: %s" % (word, path))
            return 0
        if args.rules_command == "check":
            try:
                word = _rules.check(path, block)
            except OSError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 1
            found = _rules.found_version(path)
            hook = _rules.session_hook_present()
            current = _rules.RULES_VERSION
            if hook:
                hook_line = "hook: the SessionStart hook (pl rules show) delivers the rules to every session"
            else:
                hook_line = "hook: no SessionStart hook runs pl rules show; sessions get the rules only from CLAUDE.md"
            if word == "ok":
                print("ok: %s (v%s)" % (path, current))
                print(hook_line)
                return 0
            if word == "outdated":
                if found == current:
                    print(
                        "outdated: %s (v%s, current v%s, other text; run pl rules install)" % (path, found, current),
                        file=sys.stderr,
                    )
                else:
                    print(
                        "outdated: %s (v%s, current v%s; run pl rules install)" % (path, found, current),
                        file=sys.stderr,
                    )
                print(hook_line)
                return 1
            if not args.user and not (Path(args.root) / ".packleader").is_dir():
                print("not a product folder: %s has no .packleader, so no CLAUDE.md is needed here" % args.root)
                print(hook_line)
                return 0 if hook else 1
            print(
                "%s: %s (run pl rules install)" % (word, path),
                file=sys.stderr,
            )
            print(hook_line)
            return 1
    if args.command == "upgrade":
        if args.upgrade_command == "check":
            from . import upgrade as _upgrade
            _tool = args.tool
            _pypi = {"packleader": "packleader",
                     "radarhound": "radarhound"}[_tool]
            if args.wait < 0:
                print(
                    "packleader: error: --wait must be >= 0",
                    file=sys.stderr,
                )
                return 2
            try:
                if args.version:
                    _target = args.version
                else:
                    _target = _upgrade.latest(_pypi)
            except _upgrade.UpgradeError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            _installed = _upgrade.installed(_tool)
            print("tool: %s %s -> %s" % (_tool, _installed, _target))
            if _tool == "packleader":
                _last = _upgrade.last_handoff()
                if _last is not None and _last[1] is not None and _last[1] != 0:
                    _recover = _upgrade.handoff_recover(_last[0])
                    _done = _upgrade.repaired(_recover, _installed)
                    print(
                        "last install: failed (exit %d)%s, log %s"
                        % (_last[1], ", repaired since" if _done else "", _last[0])
                    )
                    if _done:
                        pass
                    elif _recover is None:
                        print("recover: uv tool install --force packleader")
                    else:
                        print("recover: %s" % _recover)
            _own = {os.getpid(), os.getppid()}
            try:
                if args.wait and _installed != _target:
                    _busy, _ready = _upgrade.wait_ready(_own, _pypi, _target, args.wait)
                else:
                    _busy, _ready = _upgrade.busy(_own), False
                if _busy:
                    print("busy:")
                    for _line in _busy:
                        print("  %s" % _line)
                else:
                    print("busy: none")
                _ready = _ready or _upgrade.in_index(_pypi, _target)
            except _upgrade.UpgradeError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            if _ready:
                print("index: ready")
            else:
                print(
                    "index: %s not in the PyPI index yet" % _target
                )
            if _installed == _target:
                print("note: already at %s" % _target)
            if _busy:
                return 3
            if not _ready:
                return 4
            return 0
        if args.upgrade_command == "install":
            from . import upgrade as _upgrade
            _tool = args.tool
            _pypi = {"packleader": "packleader",
                     "radarhound": "radarhound"}[_tool]
            if args.wait < 0:
                print(
                    "packleader: error: --wait must be >= 0",
                    file=sys.stderr,
                )
                return 2
            try:
                if args.version:
                    _target = args.version
                else:
                    _target = _upgrade.latest(_pypi)
            except _upgrade.UpgradeError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            _installed = _upgrade.installed(_tool)
            if _installed == _target:
                print("already at %s" % _target)
                return 0
            if args.beside:
                return _install_beside(_tool, _target, args.dry_run, args.wait)
            try:
                _busy, _ready = _upgrade.wait_ready(
                    {os.getpid(), os.getppid()}, _pypi, _target, args.wait)
            except _upgrade.UpgradeError as exc:
                print("packleader: error: %s" % exc, file=sys.stderr)
                return 2
            if _busy:
                print("busy:")
                for _line in _busy:
                    print("  %s" % _line)
                return 3
            if not _ready:
                print("index: %s not in the PyPI index yet" % _target)
                return 4
            _uv = os.environ.get("PACKLEADER_UV") or shutil.which("uv")
            if not _uv:
                print("packleader: error: uv not found", file=sys.stderr)
                return 2
            _handoff = (os.name == "nt" and _tool == "packleader")
            _python = _upgrade.tool_python(_pypi)
            if args.dry_run:
                if _handoff:
                    _script_path, _log_path = _upgrade.handoff_paths()
                    try:
                        _text = _upgrade.handoff_script(
                            _uv, _pypi, _target,
                            sorted({os.getpid(), os.getppid()}), _log_path,
                            python=_python,
                        )
                    except _upgrade.UpgradeError as exc:
                        print(
                            "packleader: error: %s" % exc, file=sys.stderr)
                        return 2
                    print("would hand off: %s" % _script_path)
                    print(_text)
                    return 0
                _argv = _upgrade.install_argvs(_uv, _pypi, _target, _python)[0]
                print("would run: %s" % " ".join(_argv))
                return 0
            if _handoff:
                _script_path, _log_path = _upgrade.handoff_paths()
                try:
                    _text = _upgrade.handoff_script(
                        _uv, _pypi, _target,
                        sorted({os.getpid(), os.getppid()}), _log_path,
                        python=_python,
                    )
                except _upgrade.UpgradeError as exc:
                    print("packleader: error: %s" % exc, file=sys.stderr)
                    return 2
                try:
                    _upgrade.start_handoff(_text, _script_path)
                except OSError as exc:
                    print("packleader: error: %s" % exc, file=sys.stderr)
                    return 2
                print(
                    "installing %s==%s after this pl exits; log: %s"
                    % (_pypi, _target, _log_path)
                )
                return 0
            _rc, _tail = _upgrade.install(_uv, _pypi, _target, _python)
            for _line in _tail:
                print(_line)
            if _rc == 0:
                print("installed: %s==%s" % (_pypi, _target))
                return 0
            print(
                "packleader: error: install failed (exit %d)" % _rc,
                file=sys.stderr,
            )
            print(
                "packleader: recover: "
                + _upgrade.recover_command(_pypi, _target),
                file=sys.stderr,
            )
            return 5
    parser.print_help(sys.stdout)
    return 0
