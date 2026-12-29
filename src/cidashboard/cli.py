# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Command line of the collector."""

import argparse
import datetime
import os
from pathlib import Path

from . import nights, projects, site
from .check import check
from .collect import collect
from .github import GitHub, GitHubError
from .localcopy import LocalCopy
from .pulls import collect_pulls
from .runs import repo_problem
from .text import clean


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
    if args.copy:
        try:
            github = LocalCopy(github, args.copy)
            for artifact in github.damaged:
                _report("warning", f"the copy has a damaged zip of artifact {artifact}")
        except (OSError, ValueError, KeyError) as error:
            _report("error", f"cannot read the copy in {args.copy}: {clean(error)}")
            return 1
    args.data.mkdir(parents=True, exist_ok=True)
    since = args.since
    if since is None:
        today = datetime.datetime.now(datetime.UTC).date()
        since = today - datetime.timedelta(days=args.days)
    result = collect(entries, github, args.data, since)
    if not result.limited:
        collect_pulls(entries, github, args.data, since, result)
    for name, count in result.stored.items():
        print(f"{name}: {count} new runs")
    for name, count in result.pulls.items():
        print(f"{name}: {count} new checks of pull requests")
    for name, count in result.converted.items():
        print(f"{name}: {count} reports converted again")
    for warning in result.warnings:
        _report("warning", warning)
    for error in result.errors:
        _report("error", error)
    return 1 if result.errors else 0


def _job_text(job: dict) -> str:
    notes = []
    if job["state"] != "passed" and "failed_step" in job:
        notes.append(f"step '{clean(job['failed_step'])}'")
    if job.get("not_run"):
        notes.append(f"{job['not_run']} not run")
    return job["state"] + (f"({', '.join(notes)})" if notes else "")


def _ranges(dates: list[datetime.date]) -> str:
    ranges = [[dates[0], dates[0]]]
    for date in dates[1:]:
        if date - ranges[-1][1] == datetime.timedelta(days=1):
            ranges[-1][1] = date
        else:
            ranges.append([date, date])
    return ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in ranges)


def _nights(args: argparse.Namespace) -> int:
    entries = _load(args)
    if entries is None:
        return 1
    exclude = args.projects.with_name("exclude.yaml")
    hidden = projects.load_exclusions(exclude, entries) if exclude.exists() else {}
    now = datetime.datetime.now(datetime.UTC)
    for project in entries:
        found = nights.nights(
            project,
            nights.load(args.data, project.name),
            now,
            frozenset(run for name, run in hidden if name == project.name),
        )
        print(f"{project.name}: {len(found)} nights")
        for night in found[-args.last :]:
            jobs = " ".join(f"{name}={_job_text(job)}" for name, job in night.jobs.items())
            date = night.date or f"{night.started:%Y-%m-%d}"
            state = night.state or "running"
            print(f"  {date} {night.started:%H:%M} {night.night} {state}  {jobs}")
        if dates := nights.missing(project, found, now):
            print(f"  no night for {len(dates)} dates: {_ranges(dates)}")
        good = nights.last_good(found)
        if good:
            print(f"  last good night: {good.date or good.started.date()} {good.night}")
    return 0


def _site(args: argparse.Namespace) -> int:
    entries = _load(args)
    if entries is None:
        return 1
    if not (args.data / "runs").is_dir():
        _report("error", f"no folder 'runs' in {clean(args.data)}")
        return 1
    # Never mix with old files, and never delete a folder.
    if args.out.exists() and any(args.out.iterdir()):
        _report("error", f"{clean(args.out)} is not empty")
        return 1
    exclude = args.projects.with_name("exclude.yaml")
    hidden = projects.load_exclusions(exclude, entries) if exclude.exists() else {}
    if args.ask_visibility:
        entries = _public(entries)
        if entries is None:
            return 1
    now = datetime.datetime.now(datetime.UTC)
    built = site.build(entries, args.data, args.out, now, hidden)
    for name, count in built.nights.items():
        print(f"{name}: {count} nights")
    for problem in built.problems:
        _report("error", problem)
    # 2: the site is there, without some data. Publish it, then end red.
    return 2 if built.problems else 0


def _public(entries: list[projects.Project]) -> list[projects.Project] | None:
    """The projects whose repo is public today, or None if GitHub cannot say it."""
    github = _client()
    if github is None:
        return None
    public = []
    for project in entries:
        try:
            problem = repo_problem(github, project.repo)
        except GitHubError as error:
            _report("error", f"{project.name}: {clean(error, 300)}. Nothing is made")
            return None
        if problem:
            _report("warning", f"{project.name} is left out: {problem}")
        else:
            public.append(project)
    return public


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
    start = command.add_mutually_exclusive_group()
    start.add_argument("--days", type=int, default=30, help="how far back (default: 30)")
    start.add_argument("--since", type=datetime.date.fromisoformat, help="first day, 2026-01-31")
    command.add_argument("--copy", type=Path, help="folder with a local copy of one repo")
    command.set_defaults(run=_collect)

    command = commands.add_parser("nights", parents=[common], help="print the nights")
    command.add_argument("--data", type=Path, required=True, help="folder of the branch data")
    command.add_argument("--last", type=int, default=30, help="how many nights (default: 30)")
    command.set_defaults(run=_nights)

    command = commands.add_parser("site", parents=[common], help="make the files of the API")
    command.add_argument("--data", type=Path, required=True, help="folder of the branch data")
    command.add_argument("--out", type=Path, required=True, help="new or empty folder")
    command.add_argument(
        "--ask-visibility", action="store_true", help="leave out repos that are not public"
    )
    command.set_defaults(run=_site)

    args = parser.parse_args(argv)
    return args.run(args)
