# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The checks of pull requests. The answers are real, only the name of a person is replaced.

No project of the dashboard has a pull request from a fork, so this one is of another repo.
"""

import dataclasses
import datetime
import json

import pytest

from cidashboard import cli, projects, pulls
from cidashboard.collect import Result
from cidashboard.github import GitHubError, NotFound, RateLimited
from cidashboard.projects import PullRequests

from .conftest import ROOT, Recorded

BRIDLE = projects.load(ROOT / "projects.yaml")[0]
WEST = dataclasses.replace(
    BRIDLE, name="west", repo="zephyrproject-rtos/west", pull_requests=PullRequests("test.yml")
)
SINCE = datetime.date(2026, 5, 1)
API = "/repos/tiacsys/bridle"
RUNS = f"{API}/actions/runs"
SKIPPED, AGAIN, REPORTS = "684-c62592b7.json", "579-29a5a05a.json", "465-6b631c14.json"


class Pulls(Recorded):
    """Filters by time window, commit and branch, like GitHub."""

    def __init__(self) -> None:
        super().__init__("pulls.json")

    def get(self, path: str, **params: object):
        answer = super().get(path, **params)
        if "created" in params:
            first, last = str(params["created"]).split("..")
            runs = [r for r in answer["workflow_runs"] if first <= r["created_at"][:10] <= last]
            return {"workflow_runs": runs}
        if "head_sha" in params:
            runs = [r for r in answer["workflow_runs"] if r["head_sha"] == params["head_sha"]]
            return {"workflow_runs": runs}
        if "head" in params:
            return [pull for pull in answer if pull["head"]["label"] == params["head"]]
        return answer

    def run(self, number: int) -> dict:
        """A stored run of bridle, in both lists."""
        return Both(
            run
            for path in (RUNS, f"{API}/actions/workflows/qa-acceptance.yml/runs")
            for run in self.answers[path]["workflow_runs"]
            if run["id"] == number
        )


class Both(list):
    def change(self, **values) -> None:
        for run in self:
            run |= values


@pytest.fixture
def github() -> Pulls:
    return Pulls()


def collect(github, data, entry=BRIDLE, since=SINCE) -> Result:
    result = Result()
    pulls.collect_pulls([entry], github, data, since, result)
    return result


def stored(data, project="bridle") -> dict[str, dict]:
    files = pulls.pull_files(data, project)
    return {file.name: json.loads(file.read_text("utf-8")) for file in files}


def left_out(data) -> list[dict]:
    file = data / "pulls" / "bridle" / "left-out.json"
    return json.loads(file.read_text("utf-8"))["commits"] if file.exists() else []


def workflows(record: dict) -> list[str]:
    return sorted(run["workflow"] for run in record["runs"])


def test_one_file_for_each_pull_request_and_commit(github, tmp_path):
    result = collect(github, tmp_path)
    assert result.errors == result.warnings == []
    assert result.pulls == {"bridle": 3}
    assert sorted(stored(tmp_path)) == sorted([SKIPPED, AGAIN, REPORTS])


def test_complete_set_without_the_skipped_runs(github, tmp_path):
    collect(github, tmp_path)
    record = stored(tmp_path)[SKIPPED]
    assert {key: value for key, value in record.items() if key != "runs"} == {
        "format": 1,
        "project": "bridle",
        "pr": 684,
        "title": "ci: skip the MCXL255 libraries of hal_nxp",
        "commit": "c62592b7",
        "branch": "ci-skip-mcxl255-blobs",
    }
    assert workflows(record) == ["qa-acceptance.yml", "qa-compliance.yml", "qa-licenses.yml"]
    [test] = [run for run in record["runs"] if run["workflow"] == "qa-acceptance.yml"]
    [job] = test.pop("jobs")
    assert test == {
        "workflow": "qa-acceptance.yml",
        "name": "QA Acceptance Test",
        "run": 52518754017,
        "attempt": 1,
        "conclusion": "success",
        "created": "2026-12-29T12:17:12Z",
        "started": "2026-12-29T12:17:12Z",
    }
    steps = job.pop("steps")
    assert job == {
        "job": "Run integration tests for shields",
        "conclusion": "success",
        "wait_s": 681,
        "ci_s": 1440,
    }
    assert steps[0]["name"] == "Set up job" and "duration_s" in steps[0]


def test_runs_that_do_not_count(github, tmp_path):
    test, licenses = github.run(52518754017)[0], github.run(52518754059)[0]
    later = {"created_at": "2026-12-29T12:20:00Z"}
    github.answers[RUNS]["workflow_runs"] += [
        licenses | later | {"id": 1, "conclusion": "skipped"},
        licenses | later | {"id": 2, "conclusion": "cancelled"},
        licenses | later | {"id": 3, "head_branch": "other"},
        test | later | {"id": 4, "conclusion": "failure"},
    ]
    collect(github, tmp_path)
    runs = {run["workflow"]: run["run"] for run in stored(tmp_path)[SKIPPED]["runs"]}
    assert len(runs) == 3
    assert runs["qa-acceptance.yml"] == 52518754017
    assert 52518754059 in runs.values()


def test_newest_of_two_test_runs_counts(github, tmp_path):
    # GitHub sometimes starts the same checks twice.
    test = github.run(52518754017)[0]
    path = f"{RUNS}/52518754018/attempts/1/jobs"
    github.answers[path] = github.answers[f"{RUNS}/52518754017/attempts/1/jobs"]
    for path in (RUNS, f"{API}/actions/workflows/qa-acceptance.yml/runs"):
        github.answers[path]["workflow_runs"].insert(0, test | {"id": 52518754018})
    assert collect(github, tmp_path).pulls == {"bridle": 3}
    runs = [run["run"] for run in stored(tmp_path)[SKIPPED]["runs"]]
    assert 52518754018 in runs and 52518754017 not in runs


def test_clocks_that_are_not_equal(github, tmp_path):
    [job] = github.answers[f"{RUNS}/52518754017/attempts/1/jobs"]["jobs"]
    job["started_at"] = "2026-12-29T12:17:10Z"
    collect(github, tmp_path)
    [test] = [r for r in stored(tmp_path)[SKIPPED]["runs"] if r["workflow"] == "qa-acceptance.yml"]
    assert test["jobs"][0]["wait_s"] == 0


def test_report_as_a_job_does_not_count(github, tmp_path):
    collect(github, tmp_path)
    record = stored(tmp_path)[REPORTS]
    # One report came 152 hours later.
    [build] = [run for run in record["runs"] if run["workflow"] == "doc-build.yml"]
    assert len(github.answers[f"{RUNS}/{build['run']}/attempts/1/jobs"]["jobs"]) == 38
    assert [job["job"] for job in build["jobs"]] == ["Build and upload documentation to artifacts"]


def test_second_attempt_waits_from_its_own_start(github, tmp_path):
    collect(github, tmp_path)
    [test] = [r for r in stored(tmp_path)[AGAIN]["runs"] if r["workflow"] == "qa-acceptance.yml"]
    assert test["attempt"] == 2
    assert (test["created"], test["started"]) == ("2026-12-01T16:43:05Z", "2026-12-01T17:43:25Z")
    [job] = test["jobs"]
    assert (job["wait_s"], job["ci_s"]) == (470, 1429)
    assert "copied" not in job


def test_job_that_was_not_repeated(github, tmp_path):
    jobs = github.answers[f"{RUNS}/46694559352/attempts/2/jobs"]["jobs"]
    old = {"started_at": "2026-12-01T16:43:10Z", "completed_at": "2026-12-01T16:44:10Z"}
    jobs.append(jobs[0] | old | {"name": "Other"})
    collect(github, tmp_path)
    [test] = [r for r in stored(tmp_path)[AGAIN]["runs"] if r["workflow"] == "qa-acceptance.yml"]
    other = test["jobs"][1]
    assert other["copied"] and other["ci_s"] == 60 and "wait_s" not in other


@pytest.mark.parametrize("ignore", [("doc-remove.yml",), ()])
def test_workflow_that_starts_at_the_close(github, tmp_path, ignore):
    # Also if somebody closes the pull request some minutes after the test run started.
    [close] = [run for run in github.answers[RUNS]["workflow_runs"] if run["id"] == 46742250662]
    close["created_at"] = "2026-12-01T16:50:00Z"
    [pull] = [pull for pull in github.answers[f"{API}/pulls"] if pull["number"] == 579]
    pull["closed_at"] = "2026-12-01T16:49:57Z"
    entry = dataclasses.replace(BRIDLE, pull_requests=PullRequests("qa-acceptance.yml", ignore))
    collect(github, tmp_path, entry)
    found = workflows(stored(tmp_path)[AGAIN])
    assert "doc-remove.yml" not in found and len(found) == 5


def test_ignored_workflow(github, tmp_path):
    entry = PullRequests("qa-acceptance.yml", ("qa-licenses.yml",))
    collect(github, tmp_path, dataclasses.replace(BRIDLE, pull_requests=entry))
    assert workflows(stored(tmp_path)[SKIPPED]) == ["qa-acceptance.yml", "qa-compliance.yml"]


def test_run_much_later_does_not_belong(github, tmp_path):
    entry = dataclasses.replace(BRIDLE, pull_requests=PullRequests("qa-acceptance.yml"))
    for pull in github.answers[f"{API}/pulls"]:
        pull["closed_at"] = None
    collect(github, tmp_path, entry)
    assert "doc-remove.yml" not in workflows(stored(tmp_path)[AGAIN])


def test_pull_request_from_a_fork(github, tmp_path):
    result = collect(github, tmp_path, WEST)
    assert result.errors == result.warnings == []
    [(name, record)] = stored(tmp_path, "west").items()
    assert name == "966-e87440ea.json"
    assert len(record["runs"]) == 6
    # No name of a person, also not of the owner of the fork.
    assert "somebody" not in json.dumps(record)


def test_second_start_stores_nothing_and_asks_only_for_the_list(github, tmp_path):
    collect(github, tmp_path)
    before = stored(tmp_path)
    github.calls.clear()
    assert collect(github, tmp_path).pulls == {"bridle": 0}
    assert stored(tmp_path) == before
    paths = [path for path, _ in github.calls]
    assert paths == [API, f"{API}/actions/workflows/qa-acceptance.yml/runs"]


def test_a_repeated_test_does_not_change_the_file(github, tmp_path):
    collect(github, tmp_path)
    before = stored(tmp_path)
    old = github.run(52518754017)[0]
    new = old | {"id": 52518754018, "created_at": "2026-12-29T15:00:00Z"}
    for path in (RUNS, f"{API}/actions/workflows/qa-acceptance.yml/runs"):
        github.answers[path]["workflow_runs"].append(new)
    assert collect(github, tmp_path).pulls == {"bridle": 0}
    assert stored(tmp_path) == before


def now(monkeypatch, text: str) -> None:
    """Set the clock of the collector."""

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.datetime.fromisoformat(text)

    monkeypatch.setattr("cidashboard.pulls.datetime.datetime", Clock)


def test_other_checks_can_still_start(github, tmp_path, monkeypatch):
    since = datetime.date(2026, 12, 29)
    now(monkeypatch, "2026-12-29T12:27:00Z")
    result = collect(github, tmp_path, since=since)
    assert result.warnings == [] and stored(tmp_path) == {} and left_out(tmp_path) == []
    now(monkeypatch, "2026-12-29T12:27:30Z")
    collect(github, tmp_path, since=since)
    assert list(stored(tmp_path)) == [SKIPPED]


def test_check_that_still_runs(github, tmp_path, monkeypatch):
    since = datetime.date(2026, 12, 29)
    github.run(52518754059).change(status="in_progress", conclusion=None)
    now(monkeypatch, "2026-12-30T12:00:00Z")
    result = collect(github, tmp_path, since=since)
    assert result.warnings == [] and stored(tmp_path) == {} and left_out(tmp_path) == []
    # After a week nobody waits for it any more.
    now(monkeypatch, "2027-01-06T12:00:00Z")
    [warning] = collect(github, tmp_path, since=since).warnings
    assert warning.endswith("not stored, try 1: a check did not end")
    [entry] = left_out(tmp_path)
    assert entry["commit"] == "c62592b7" and entry["branch"] == "ci-skip-mcxl255-blobs"
    github.calls.clear()
    collect(github, tmp_path, since=since)
    assert len(github.calls) == 2


def test_run_without_a_pull_request(github, tmp_path, monkeypatch):
    github.answers[f"{API}/pulls"].clear()
    since = datetime.date(2026, 12, 29)
    now(monkeypatch, "2026-12-29T13:00:00Z")
    monkeypatch.setattr(pulls, "is_late", lambda run: False)
    assert collect(github, tmp_path, since=since).warnings == [] == left_out(tmp_path)
    monkeypatch.setattr(pulls, "is_late", lambda run: True)
    collect(github, tmp_path, since=since)
    assert left_out(tmp_path)[0]["reason"] == "no pull request has this commit"


def test_run_whose_jobs_are_gone(github, tmp_path, monkeypatch):
    # An old run: GitHub deletes the jobs after some time.
    del github.answers[f"{RUNS}/25888182916/attempts/1/jobs"]
    asked = []
    # Three tries, at least a day apart. Then GitHub is not asked again.
    for time in ("01T10", "02T09", "02T11", "03T12", "04T13", "09T10"):
        now(monkeypatch, f"2027-01-{time}:00:00Z")
        github.calls.clear()
        warnings = collect(github, tmp_path).warnings
        asked.append(sum(path.endswith("25888182916/attempts/1/jobs") for path, _ in github.calls))
        if time == "03T12":
            assert warnings == [
                "bridle: checks of run 25888182916: left out for good: "
                "GitHub does not have the jobs of run 25888182916"
            ]
    assert asked == [1, 0, 1, 1, 0, 0]
    [entry] = left_out(tmp_path)
    assert (entry["commit"], entry["branch"], entry["tries"]) == ("6b631c14", "next", 3)
    assert sorted(stored(tmp_path)) == sorted([SKIPPED, AGAIN])


def test_jobs_that_come_back(github, tmp_path, monkeypatch):
    path = f"{RUNS}/25888182916/attempts/1/jobs"
    jobs = github.answers.pop(path)
    now(monkeypatch, "2027-01-01T10:00:00Z")
    collect(github, tmp_path)
    assert left_out(tmp_path)[0]["tries"] == 1
    github.answers[path] = jobs
    now(monkeypatch, "2027-01-02T10:00:00Z")
    assert collect(github, tmp_path).pulls == {"bridle": 1}
    assert left_out(tmp_path) == [] and REPORTS in stored(tmp_path)


@pytest.mark.parametrize("path", [f"{API}/pulls", RUNS])
def test_list_that_is_not_found_says_nothing_about_a_commit(github, tmp_path, path):
    answer = github.answers.pop(path)
    assert len(collect(github, tmp_path).warnings) == 3
    assert left_out(tmp_path) == []
    github.answers[path] = answer
    assert collect(github, tmp_path).pulls == {"bridle": 3}


@pytest.mark.parametrize("good", [True, False])
def test_only_failures_in_a_row_stop(github, tmp_path, monkeypatch, good):
    monkeypatch.setattr(pulls, "MAX_FAILURES", 2)
    real = github.get
    broken = {"52518754017", "25888182916"} | (set() if good else {"46694559352"})

    def get(path, **params):
        if path.endswith("/jobs") and path.split("/")[-4] in broken:
            raise GitHubError("no connection")
        return real(path, **params)

    github.get = get
    result = collect(github, tmp_path)
    assert result.pulls == {"bridle": int(good)}
    assert len(result.errors) == (0 if good else 1)


def test_job_that_ends_before_it_starts(github, tmp_path):
    [job] = github.answers[f"{RUNS}/52518754017/attempts/1/jobs"]["jobs"]
    job["completed_at"] = "2026-12-29T12:28:32Z"
    collect(github, tmp_path)
    [test] = [r for r in stored(tmp_path)[SKIPPED]["runs"] if r["workflow"] == "qa-acceptance.yml"]
    assert (test["jobs"][0]["wait_s"], test["jobs"][0]["ci_s"]) == (681, 0)


def test_two_forks_with_the_same_commit_and_branch(github, tmp_path):
    collect(github, tmp_path, WEST)
    assert stored(tmp_path, "west")["966-e87440ea.json"]["fork"] == 1
    west = "/repos/zephyrproject-rtos/west"
    for path in (f"{west}/actions/runs", f"{west}/actions/workflows/test.yml/runs"):
        runs = github.answers[path]["workflow_runs"]
        copy = json.loads(json.dumps(runs))
        for run in copy:
            run["head_repository"] = {"full_name": "other/west", "id": 2}
        runs += copy
    [pull] = github.answers[f"{west}/pulls"]
    other = json.loads(json.dumps(pull)) | {"number": 967}
    other["head"]["label"] = "other:westcommand-type"
    github.answers[f"{west}/pulls"].append(other)
    collect(github, tmp_path, WEST)
    assert sorted(stored(tmp_path, "west")) == ["966-e87440ea.json", "967-e87440ea.json"]


def test_broken_connection_is_not_for_good(github, tmp_path):
    real = github.get

    def get(path, **params):
        if path == f"{RUNS}/25888182916/attempts/1/jobs":
            raise GitHubError("no connection")
        return real(path, **params)

    github.get = get
    result = collect(github, tmp_path)
    assert len(result.warnings) == 1 and left_out(tmp_path) == []
    github.get = real
    assert collect(github, tmp_path).pulls == {"bridle": 1}


def test_request_limit_stops_and_the_next_start_continues(github, tmp_path):
    real, count = github.get, 0

    def get(path, **params):
        nonlocal count
        count += 1
        if count > 7:
            raise RateLimited("the request limit is used up")
        return real(path, **params)

    github.get = get
    [error] = collect(github, tmp_path).errors
    assert error.endswith("The next start continues")
    assert list(stored(tmp_path)) == [SKIPPED]
    github.get = real
    assert collect(github, tmp_path).pulls == {"bridle": 2}


def test_repo_that_is_not_public(github, tmp_path):
    github.answers[API]["visibility"] = "private"
    collect(github, tmp_path)
    assert [path for path, _ in github.calls] == [API]


def test_title_is_cleaned(github, tmp_path):
    [pull] = [pull for pull in github.answers[f"{API}/pulls"] if pull["number"] == 684]
    pull["title"] = "a\n::error::b" + "x" * 500
    collect(github, tmp_path)
    title = stored(tmp_path)[SKIPPED]["title"]
    assert title.startswith("a ::error::b") and len(title) == 200


def test_the_pull_request_that_was_open_at_that_time(github, tmp_path):
    # A newer one of the same branch was open for a short time before the run.
    [newer] = [pull for pull in github.answers[f"{API}/pulls"] if pull["number"] == 581]
    newer |= {"created_at": "2026-12-01T16:00:00Z", "closed_at": "2026-12-01T16:10:00Z"}
    collect(github, tmp_path)
    assert AGAIN in stored(tmp_path)


@pytest.mark.parametrize("closed", ["16:45:00", "16:43:03"])
def test_pull_request_that_opens_shortly_after_the_run(github, tmp_path, closed):
    # 579 of the branch `next` is closed at the time of its test run. Then 581 opens.
    pulls_of_bridle = {pull["number"]: pull for pull in github.answers[f"{API}/pulls"]}
    pulls_of_bridle[579]["closed_at"] = f"2026-12-01T{closed}Z"
    pulls_of_bridle[581]["created_at"] = "2026-12-01T16:47:00Z"
    collect(github, tmp_path)
    assert len(stored(tmp_path)[AGAIN]["runs"]) == 5


def test_only_pull_request_is_a_little_newer_than_the_run(github, tmp_path):
    [pull] = [pull for pull in github.answers[f"{API}/pulls"] if pull["number"] == 684]
    pull["created_at"] = "2026-12-29T12:18:00Z"
    collect(github, tmp_path)
    assert SKIPPED in stored(tmp_path)


def test_a_full_window_is_halved(tmp_path):
    asked = []

    class Full:
        def get(self, path, per_page, page, created, **params):
            if not path.endswith("/runs"):
                raise NotFound(path)
            first, last = created.split("..")
            asked.append((first, last)) if page == 1 else None
            full = first != last or first == "2026-12-03"
            run = {"id": hash((created, page)), "created_at": first}
            return {"workflow_runs": [run] * (100 if full else 1)}

    days = [datetime.date(2026, 12, day) for day in (1, 4)]
    found, cut = pulls.passed_pull_runs(Full(), "tiacsys/bridle", "t.yml", *days)
    assert cut
    assert {first for first, last in asked if first == last} == {
        f"2026-12-0{day}" for day in range(1, 5)
    }
    assert {run["created_at"] for run in found} >= {"2026-12-01", "2026-12-04"}


@pytest.mark.parametrize("limited", [False, True])
def test_command_line(github, tmp_path, monkeypatch, capsys, limited):
    def runs_of_main(*args):
        return Result(limited=limited)

    monkeypatch.setattr(cli, "GitHub", lambda token: github)
    monkeypatch.setattr(cli, "collect", runs_of_main)
    arguments = ["collect", "--data", str(tmp_path), "--since", "2026-05-01"]
    cli.main([*arguments, "--projects", str(ROOT / "projects.yaml")])
    out = capsys.readouterr().out
    # When the request limit is used up, nothing more is asked.
    assert ("bridle: 3 new checks of pull requests" in out) == (not limited)
    assert bool(github.calls) == (not limited)
