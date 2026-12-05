"""Command line interface for Packleader."""

from __future__ import annotations

import argparse
import sys

from . import __version__, banner, config, install_check
from . import jobs
from .product import Product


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
    job_parser = sub.add_parser("job", help="manage background jobs")
    job_sub = job_parser.add_subparsers(dest="job_command")
    job_sub.required = True
    job_start = job_sub.add_parser("start", help="start a background job")
    job_start.add_argument("--root", default=".", help="project root")
    job_start.add_argument("--cwd", default=None, help="working directory")
    job_start.add_argument("--tag", default="job", help="job tag")
    job_start.add_argument(
        "cmd", nargs=argparse.REMAINDER, default=[], help="command to run"
    )
    job_state = job_sub.add_parser("state", help="show job state")
    job_state.add_argument("job_id", help="job id")
    job_state.add_argument("--root", default=".", help="project root")
    job_stop = job_sub.add_parser("stop", help="stop a running job")
    job_stop.add_argument("job_id", help="job id")
    job_stop.add_argument("--root", default=".", help="project root")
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
        help="activity glob relative to root",
    )
    wait_parser = sub.add_parser("wait", help="wait for a job to finish")
    wait_parser.add_argument("job_id", help="job id")
    wait_parser.add_argument("--root", default=".", help="project root")
    wait_parser.add_argument(
        "--poll", type=float, default=60.0, help="poll interval in seconds"
    )
    return parser


def main(argv=None) -> int:
    """Run the CLI; return the process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        banner.show(sys.stdout)
        parser.print_help(sys.stdout)
        return 0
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
        product = Product.from_config(loaded.data)
        print(
            "ok: product %s, %d member(s), %d host(s)"
            % (product.name, len(product.members), len(product.hosts))
        )
        return 0
    if args.command == "job":
        try:
            if args.job_command == "start":
                cmd = list(args.cmd)
                if cmd[:1] == ["--"]:
                    cmd = cmd[1:]
                if not cmd:
                    parser.error("CMD is required")
                job_id = jobs.start(
                    args.root, cmd, cwd=args.cwd, tag=args.tag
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
        except jobs.JobError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
    if args.command == "watch":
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
            return jobs.EXIT_CODES[last.kind]
        except jobs.JobError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
    if args.command == "wait":
        try:
            last = None
            for event in jobs.watch(
                args.root, args.job_id, poll_s=args.poll,
                silent_min=float("inf"),
            ):
                last = event
            if last is None:
                return 0
            print(last.line, flush=True)
            return jobs.EXIT_CODES[last.kind]
        except jobs.JobError as exc:
            print("packleader: error: %s" % exc, file=sys.stderr)
            return 2
    parser.print_help(sys.stdout)
    return 0
