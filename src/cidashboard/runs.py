# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Read the runs of a project. The check and the collector use this."""

import datetime
from collections.abc import Sequence
from typing import Any

from .github import GitHub, NotFound
from .text import clean

BRANCH = "main"
# Not pull_request: the branch of a pull request from a fork can also be `main`.
EVENTS = ("schedule", "push", "workflow_run", "workflow_dispatch")
PULL = "pull_request"
PAGES = 10  # of 100 entries. GitHub also gives at most 1000 runs for a filter.


def repo_problem(github: GitHub, repo: str) -> str | None:
    """Return why the repo must not be read, or None if it is public.

    Ask this before all other requests for a repo.
    """
    try:
        answer = github.get(f"/repos/{repo}")
    except NotFound:
        return f"'{repo}' does not exist, or it is not public"
    if answer.get("visibility") != "public" or answer.get("private") is not False:
        return f"'{repo}' is not public"
    if answer["full_name"].lower() != repo.lower():
        return f"'{repo}' now has the name '{clean(answer['full_name'])}'"
    return None


def counts(run: dict[str, Any], repo: str) -> bool:
    """Is this a run of `main` of the repo itself?"""
    head = run.get("head_repository") or {}
    return (
        run.get("event") in EVENTS
        and run.get("head_branch") == BRANCH
        and str(head.get("full_name")).lower() == repo.lower()
    )


def all_items(github: GitHub, path: str, key: str, **params: object) -> list[dict[str, Any]]:
    """Return the list `key` of all pages of an answer."""
    items: list[dict[str, Any]] = []
    for page in range(1, PAGES + 1):
        answer = github.get(path, per_page=100, page=page, **params)[key]
        items += answer
        if len(answer) < 100:
            break
    return items


def main_runs(
    github: GitHub, repo: str, workflow: str, limit: int, events: Sequence[str] = EVENTS
) -> list[dict[str, Any]]:
    """Return the newest finished runs that count, at most `limit`, newest first.

    Each event has a request of its own. So the runs of pull requests cannot
    push other runs out of the answer. Raises NotFound without the workflow.
    """
    found: list[dict[str, Any]] = []
    for event in events:
        answer = github.get(
            _runs_path(repo, workflow),
            branch=BRANCH,
            event=event,
            status="completed",
            per_page=limit,
        )
        found += [run for run in answer["workflow_runs"] if counts(run, repo)]
    return sorted(found, key=lambda run: run["created_at"], reverse=True)[:limit]


def runs_since(
    github: GitHub, repo: str, workflow: str, since: datetime.date
) -> tuple[list[dict[str, Any]], bool]:
    """Return all finished runs that count, created on `since` or later.

    The second value is true if the list of GitHub was full, so runs can be missing.
    """
    found: list[dict[str, Any]] = []
    cut = False
    for event in EVENTS:
        answer = all_items(
            github,
            _runs_path(repo, workflow),
            "workflow_runs",
            branch=BRANCH,
            event=event,
            status="completed",
            created=f">={since.isoformat()}",
        )
        cut = cut or len(answer) >= PAGES * 100
        found += [run for run in answer if counts(run, repo)]
    return found, cut


def passed_pull_runs(
    github: GitHub, repo: str, workflow: str, since: datetime.date, until: datetime.date
) -> tuple[list[dict[str, Any]], bool]:
    """Return the passed runs of a workflow in pull requests, created from `since` to `until`.

    GitHub gives at most 1000 runs for one query. So this asks for one time window after the
    other, and halves a window that is full. The second value is true if one day is full.
    """
    found: dict[int, dict[str, Any]] = {}
    cut = False
    windows = [(since, until)]
    while windows:
        first, last = windows.pop()
        if first > last:
            continue
        answer = all_items(
            github,
            _runs_path(repo, workflow),
            "workflow_runs",
            event=PULL,
            status="success",
            created=f"{first}..{last}",
        )
        found |= {run["id"]: run for run in answer}
        if len(answer) >= PAGES * 100:
            if first == last:
                cut = True
            else:
                middle = first + (last - first) // 2
                windows += [(first, middle), (middle + datetime.timedelta(days=1), last)]
    return list(found.values()), cut


def passed_pull_run(github: GitHub, repo: str, workflow: str) -> bool:
    """Did the workflow pass in at least one pull request?"""
    answer = github.get(_runs_path(repo, workflow), event=PULL, status="success", per_page=1)
    return bool(answer["workflow_runs"])


def _runs_path(repo: str, workflow: str) -> str:
    return f"/repos/{repo}/actions/workflows/{workflow}/runs"
