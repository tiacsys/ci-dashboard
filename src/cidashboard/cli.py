# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Command line of the collector."""

import argparse
import datetime
import os
from pathlib import Path

from . import projects
from .check import check
from .collect import collect
from .github import GitHub, GitHubError


def _report(level: str, message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # An annotation, so that the pull request shows the message.
        print(f"::{level}::{message.replace('%', '%25')}")
    else:
        print(f"{level}: {message}")


def _load(args: argparse.Namespace) -> list[projects.Project] | None:
    try:
        entries = projects.load(args.projects)
        exclude = args.projects.with_name("exclude.yaml")
        if exclude.exists():
            projects.load_exclusions(exclude, entries)
    except projects.ProjectsError as error:
        for problem in error.problems:
            _report("error", problem)
        return None
    return entries


def _client() -> GitHub | None:
    try:
        return GitHub(os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    except GitHubError as error:
        _report("error", str(error))
        return None


def _check(args: argparse.Namespace) -> int:
    entries = _load(args)
    if entries is None:
        return 1
    if args.offline:
        print(f"format of {len(entries)} projects is correct")
        return 0
    github = _client()
    if github is None:
        return 1
    result = check(entries, github)
    for warning in result.warnings:
        _report("warning", warning)
    for error in result.errors:
        _report("error", error)
    print(f"{len(entries)} projects: {len(result.errors)} errors, {len(result.warnings)} warnings")
    return 1 if result.errors else 0


def _collect(args: argparse.Namespace) -> int:
    entries = _load(args)
    github = _client()
    if entries is None or github is None:
        return 1
    args.data.mkdir(parents=True, exist_ok=True)
    today = datetime.datetime.now(datetime.UTC).date()
    result = collect(entries, github, args.data, today - datetime.timedelta(days=args.days))
    for name, count in result.stored.items():
        print(f"{name}: {count} new runs")
    for name, count in result.converted.items():
        print(f"{name}: {count} reports converted again")
    for warning in result.warnings:
        _report("warning", warning)
    for error in result.errors:
        _report("error", error)
    return 1 if result.errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cidashboard", description=__doc__)
    commands = parser.add_subparsers(required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--projects", type=Path, default=Path("projects.yaml"))

    command = commands.add_parser("check", parents=[common], help="check projects.yaml")
    command.add_argument("--offline", action="store_true", help="check only the format")
    command.set_defaults(run=_check)

    command = commands.add_parser("collect", parents=[common], help="store new runs")
    command.add_argument("--data", type=Path, required=True, help="folder of the branch data")
    command.add_argument("--days", type=int, default=30, help="how far back (default: 30)")
    command.set_defaults(run=_collect)

    args = parser.parse_args(argv)
    return args.run(args)
