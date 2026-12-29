# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Which runs of a project count. The check and the collector use this."""

from collections.abc import Sequence
from typing import Any

from .github import GitHub

BRANCH = "main"
# Not pull_request: the branch of a pull request from a fork can also be `main`.
EVENTS = ("schedule", "push", "workflow_run", "workflow_dispatch")


def counts(run: dict[str, Any], repo: str) -> bool:
    """Is this a run of `main` of the repo itself?"""
    head = run.get("head_repository") or {}
    return (
        run.get("event") in EVENTS
        and run.get("head_branch") == BRANCH
        and str(head.get("full_name")).lower() == repo.lower()
    )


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
            f"/repos/{repo}/actions/workflows/{workflow}/runs",
            branch=BRANCH,
            event=event,
            status="completed",
            per_page=limit,
        )
        found += [run for run in answer["workflow_runs"] if counts(run, repo)]
    return sorted(found, key=lambda run: run["created_at"], reverse=True)[:limit]
