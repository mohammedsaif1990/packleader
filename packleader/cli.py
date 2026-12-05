"""Command line interface for Packleader."""

from __future__ import annotations

import argparse
import sys

from . import __version__, banner, config, install_check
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
    parser.print_help(sys.stdout)
    return 0
