# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Command line of the collector."""

import argparse
import os
from pathlib import Path

from . import projects
from .check import check
from .github import GitHub, GitHubError


def _report(level: str, message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # An annotation, so that the pull request shows the message.
        print(f"::{level}::{message.replace('%', '%25')}")
    else:
        print(f"{level}: {message}")


def _check(args: argparse.Namespace) -> int:
    try:
        entries = projects.load(args.projects)
    except projects.ProjectsError as error:
        for problem in error.problems:
            _report("error", problem)
        return 1
    if args.offline:
        print(f"format of {len(entries)} projects is correct")
        return 0

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        github = GitHub(token)
    except GitHubError as error:
        _report("error", str(error))
        return 1
    result = check(entries, github)
    for warning in result.warnings:
        _report("warning", warning)
    for error in result.errors:
        _report("error", error)
    print(f"{len(entries)} projects: {len(result.errors)} errors, {len(result.warnings)} warnings")
    return 1 if result.errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cidashboard", description=__doc__)
    commands = parser.add_subparsers(required=True)

    command = commands.add_parser("check", help="check projects.yaml")
    command.add_argument("--projects", type=Path, default=Path("projects.yaml"))
    command.add_argument("--offline", action="store_true", help="check only the format")
    command.set_defaults(run=_check)

    args = parser.parse_args(argv)
    return args.run(args)
