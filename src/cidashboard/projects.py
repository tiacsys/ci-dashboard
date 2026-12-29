# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Read projects.yaml and exclude.yaml and check their format."""

import datetime
import json
import zoneinfo
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from .text import clean

DEFAULT_LOGS_DAYS = 90  # the default of GitHub
# Files of the time zone database that are not the zone of a place.
NOT_ZONES = {"Factory", "localtime", "posixrules"}


class ProjectsError(Exception):
    """projects.yaml or exclude.yaml is wrong. `problems` has one message for each fault."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Planned:
    """From this date, the night is planned for this local time."""

    from_date: datetime.date
    time: datetime.time
    zone: zoneinfo.ZoneInfo


@dataclass(frozen=True)
class Night:
    workflow: str
    event: str
    planned: tuple[Planned, ...] = ()


@dataclass(frozen=True)
class Job:
    name: str
    workflow: str
    job: str
    step: str
    report: tuple[str, ...]
    depth: str


@dataclass(frozen=True)
class PullRequests:
    """The workflow with the tests of a pull request, and the workflows that do not count."""

    workflow: str
    ignore: tuple[str, ...] = ()


@dataclass(frozen=True)
class Project:
    name: str
    repo: str
    night: Night
    jobs: tuple[Job, ...]
    logs_days: int = DEFAULT_LOGS_DAYS
    pull_requests: PullRequests | None = None


class _Loader(yaml.SafeLoader):
    """Like SafeLoader, but dates stay text, and keys are text and occur once."""

    yaml_implicit_resolvers = {
        first: [(tag, regexp) for tag, regexp in found if tag != "tag:yaml.org,2002:timestamp"]
        for first, found in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def compose_mapping_node(self, anchor: str | None) -> yaml.MappingNode:
        # Checked here, before merge keys ("<<") add the keys of other mappings.
        node = super().compose_mapping_node(anchor)
        seen = set()
        for key, _ in node.value:
            if key.tag not in ("tag:yaml.org,2002:str", "tag:yaml.org,2002:merge"):
                raise yaml.composer.ComposerError(None, None, "a key must be text", key.start_mark)
            if key.value in seen:
                raise yaml.composer.ComposerError(
                    None, None, f"the key '{clean(key.value)}' occurs twice", key.start_mark
                )
            seen.add(key.value)
        return node


def load(path: Path) -> list[Project]:
    """Return the projects of the file, or raise ProjectsError."""
    return parse(_text(path))


def parse(text: str) -> list[Project]:
    data = _read(text, "projects.schema.json", "projects.yaml")
    problems: list[str] = []
    projects = [_project(name, entry, problems) for name, entry in data.items()]
    if problems:
        raise ProjectsError(problems)
    return projects


def load_exclusions(path: Path, projects: list[Project]) -> dict[tuple[str, int], str]:
    """Return the reason for each hidden run, by project and run id."""
    data = _read(_text(path), "exclude.schema.json", "exclude.yaml")
    known = {project.name for project in projects}
    unknown = [f"exclude.yaml: no project '{clean(name)}'" for name in data if name not in known]
    if unknown:
        raise ProjectsError(unknown)
    return {(name, line["run"]): line["reason"] for name, lines in data.items() for line in lines}


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ProjectsError([f"{path}: {error}"]) from None


def _read(text: str, schema: str, file: str) -> Any:
    """Read YAML and check it with a schema of this package."""
    try:
        data = yaml.load(text, Loader=_Loader)
        schema_file = resources.files(__package__) / schema
        validator = jsonschema.Draft202012Validator(json.loads(schema_file.read_text("utf-8")))
        errors = sorted(
            validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]
        )
        messages = [_message(error, file) for error in errors]
    except yaml.YAMLError as error:
        raise ProjectsError([f"{file} is not valid YAML: {clean(error, 500)}"]) from None
    except Exception:  # odd tags, very long numbers, deep nesting
        raise ProjectsError(
            [f"cannot read {file}: write only text, whole numbers and lists, without '!!' tags"]
        ) from None
    if messages:
        raise ProjectsError(messages)
    return data


def _message(error: jsonschema.ValidationError, file: str) -> str:
    where = ".".join(str(part) for part in error.absolute_path) or file
    message = error.message
    if list(error.schema_path)[-1:] == [False] or error.validator is None:
        message = "this field is only for 'event: schedule'"
    elif error.validator == "pattern" and "description" in error.schema:
        message = f"'{clean(error.instance, 80)}' is not {error.schema['description']}"
    return f"{clean(where)}: {clean(message, 300)}"


def _project(name: str, entry: dict[str, Any], problems: list[str]) -> Project:
    night = entry["night"]
    planned = []
    for line in night.get("planned", []):
        time, zone = line["at"].split(" ")
        where = f"{name}.night.planned"
        try:
            from_date = datetime.date.fromisoformat(line["from"])
        except ValueError:
            problems.append(f"{where}: '{clean(line['from'])}' is not a date")
            continue
        try:
            if zone in NOT_ZONES:
                raise ValueError
            at = datetime.time.fromisoformat(time)
            planned.append(Planned(from_date, at, zoneinfo.ZoneInfo(zone)))
        except (ValueError, OSError, zoneinfo.ZoneInfoNotFoundError):
            problems.append(f"{where}: '{clean(zone)}' is not a time zone")
    dates = [line.from_date for line in planned]
    if dates != sorted(set(dates)):
        problems.append(f"{name}.night.planned: the dates must go up, each one once")

    logs_days = entry.get("logs_days", DEFAULT_LOGS_DAYS)
    if not isinstance(logs_days, int):  # the schema accepts 30.0
        problems.append(f"{name}.logs_days: {logs_days} is not a whole number")

    jobs = tuple(
        Job(
            key,
            job["workflow"],
            job["job"],
            job["step"],
            tuple(job.get("report", ())),
            job["depth"],
        )
        for key, job in entry["jobs"].items()
    )
    used: dict[tuple[str, str], str] = {}
    for job in jobs:
        other = used.setdefault((job.workflow, job.job), job.name)
        if other != job.name:
            problems.append(f"{name}.jobs.{job.name}: same workflow and job as '{other}'")

    pulls = None
    if entry_pulls := entry.get("pull_requests"):
        pulls = PullRequests(entry_pulls["workflow"], tuple(entry_pulls.get("ignore", ())))
        if pulls.workflow in pulls.ignore:
            problems.append(
                f"{name}.pull_requests: '{pulls.workflow}' has the tests, it cannot be in 'ignore'"
            )

    return Project(
        name,
        entry["repo"],
        Night(night["workflow"], night["event"], tuple(planned)),
        jobs,
        logs_days,
        pulls,
    )
