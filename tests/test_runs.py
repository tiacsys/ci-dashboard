# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import pytest

from cidashboard.runs import counts, main_runs


def run(**changes):
    good = {
        "id": 1,
        "event": "push",
        "head_branch": "main",
        "head_repository": {"full_name": "tiacsys/demo"},
        "created_at": "2026-12-01T00:00:00Z",
    }
    return good | changes


@pytest.mark.parametrize("event", ["schedule", "push", "workflow_run", "workflow_dispatch"])
def test_run_of_main_counts(event):
    assert counts(run(event=event), "tiacsys/demo")


@pytest.mark.parametrize(
    "changes",
    [
        {"event": "pull_request"},
        {"event": "pull_request_target"},
        {"head_branch": "topic"},
        {"head_repository": {"full_name": "someone/demo"}},
        {"head_repository": None},
    ],
)
def test_run_that_does_not_count(changes):
    assert not counts(run(**changes), "tiacsys/demo")


def test_newest_runs_of_all_events():
    stored = [
        run(id=1, created_at="2026-12-01T00:00:00Z"),
        run(id=2, event="schedule", created_at="2026-12-03T00:00:00Z"),
        run(id=3, created_at="2026-12-02T00:00:00Z"),
        run(id=4, head_repository={"full_name": "someone/demo"}),
        run(id=5, event="pull_request", created_at="2026-12-09T00:00:00Z"),
    ]
    asked = []

    class Fake:
        def get(self, path, **params):
            asked.append(params["event"])
            return {"workflow_runs": [r for r in stored if r["event"] == params["event"]]}

    found = main_runs(Fake(), "tiacsys/demo", "a.yml", limit=2)
    assert [r["id"] for r in found] == [2, 3]
    assert "pull_request" not in asked
