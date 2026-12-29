# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The import from a local copy must give the same files as from GitHub."""

import datetime
import hashlib
import json

import pytest

from cidashboard import cli, projects
from cidashboard.collect import collect
from cidashboard.github import NotFound, TooLarge
from cidashboard.localcopy import LocalCopy
from cidashboard.runs import passed_pull_runs

from .conftest import ROOT, Recorded, archive

BRIDLE = projects.load(ROOT / "projects.yaml")[0]
SINCE = datetime.date(2026, 9, 1)
REPO = "/repos/tiacsys/bridle"


def stored(data) -> dict[str, dict]:
    return {
        str(path.relative_to(data)): json.loads(path.read_text("utf-8"))
        for path in (data / "runs").rglob("*.json")
    }


def make_copy(folder, github: Recorded) -> None:
    """Write the answers of `github` in the form of a local copy."""
    (folder / "jobs").mkdir(parents=True)
    (folder / "zip").mkdir()
    runs, rows = [], []
    for path, answer in github.answers.items():
        if path.endswith("/runs"):
            workflow = path.split("/")[-2]
            for run in answer["workflow_runs"]:
                runs.append(
                    {k: v for k, v in run.items() if k != "head_repository"}
                    | {
                        "status": "completed",
                        "path": f".github/workflows/{workflow}",
                        "html_url": f"https://github.com/tiacsys/bridle/actions/runs/{run['id']}",
                    }
                )
    for run in runs:
        number, attempt = run["id"], run["run_attempt"]
        jobs = github.answers[f"{REPO}/actions/runs/{number}/attempts/{attempt}/jobs"]["jobs"]
        add = {"status": "completed", "run_attempt": attempt, "run_id": number}
        full = [job | add for job in jobs]
        (folder / "jobs" / f"{number}.json").write_text(json.dumps({"jobs": full}))
        for a in github.answers[f"{REPO}/actions/runs/{number}/artifacts"]["artifacts"]:
            row = [a["id"], a["name"], a["size_in_bytes"], a["created_at"], "x", number, "main"]
            rows.append("\t".join(map(str, row)))
            data = github.download("unused", 0)
            (folder / "zip" / f"{a['id']}.zip").write_bytes(data)
    (folder / "runs-main.jsonl").write_text("".join(json.dumps(run) + "\n" for run in runs))
    (folder / "artifacts.tsv").write_text("\n".join(rows) + "\n")


class Deleted(Recorded):
    """GitHub after it deleted the reports and lists no run any more."""

    def get(self, path: str, **params: object):
        if path.endswith("/runs"):
            return {"workflow_runs": []}
        # The copy has only the jobs of the last attempt.
        earlier = any(f"{run}/attempts/1/" in path for run in (33951566578, 36524341228))
        if path.endswith(("/artifacts", "/jobs")) and not earlier:
            return {"artifacts": [], "jobs": []}
        return super().get(path, **params)

    def download(self, path, limit, digest=None):
        raise AssertionError("the copy has the report")


def test_same_files_as_from_github(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    collect([BRIDLE], Recorded("runs.json"), tmp_path / "online", SINCE)

    github = Deleted("runs.json")
    copy = LocalCopy(github, tmp_path / "copy")
    result = collect([BRIDLE], copy, tmp_path / "imported", SINCE)

    assert result.errors == []
    online, imported = stored(tmp_path / "online"), stored(tmp_path / "imported")
    assert imported == online
    assert any("tests" in job for record in imported.values() for job in record["jobs"])

    assert collect([BRIDLE], copy, tmp_path / "imported", SINCE).stored == {"bridle": 0}


def test_visibility_comes_from_github(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    github = Recorded("runs.json")
    github.answers[REPO]["private"] = True
    result = collect([BRIDLE], LocalCopy(github, tmp_path / "copy"), tmp_path / "data", SINCE)
    assert result.errors == ["bridle: 'tiacsys/bridle' is not public"]
    assert stored(tmp_path / "data") == {}


def test_start_date(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    copy = LocalCopy(Deleted("runs.json"), tmp_path / "copy")
    result = collect([BRIDLE], copy, tmp_path / "data", datetime.date(2026, 12, 29))
    assert result.stored == {"bridle": 2}


def test_copy_of_another_repo_is_not_used(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    github = Recorded("runs.json")
    copy = LocalCopy(github, tmp_path / "copy")
    with pytest.raises(NotFound):
        copy.get("/repos/tiacsys/other/actions/runs/1/artifacts")


def test_too_large_file_of_the_copy(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    copy = LocalCopy(Recorded("runs.json"), tmp_path / "copy")
    with pytest.raises(TooLarge):
        copy.download(f"{REPO}/actions/artifacts/18132245400/zip", 10)


REPORT = 18132245400


def test_artifact_without_zip_does_not_hide_github(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    run, listed = next(
        (run, found)
        for run, found in LocalCopy(Recorded("runs.json"), tmp_path / "copy").artifacts.items()
    )
    (tmp_path / "copy" / "zip" / f"{listed[0]['id']}.zip").unlink()
    with (tmp_path / "copy" / "artifacts.tsv").open("a") as rows:
        rows.write(f"999\tother\t1\t2026-12-29T00:00:00Z\tx\t{run}\tmain\n")
    (tmp_path / "copy" / "zip" / "999.zip").write_bytes(archive({"a.xml": b"<testsuites/>"}))
    github = Recorded("runs.json")
    copy = LocalCopy(github, tmp_path / "copy")
    path = f"{REPO}/actions/runs/{run}/artifacts"
    ids = {a["id"] for a in copy.get(path, page=1)["artifacts"]}
    assert ids == {999} | {a["id"] for a in github.answers[path]["artifacts"]}
    assert copy.get(path, page=2) == {"artifacts": []}


@pytest.mark.parametrize("content", [b"", b"not a zip", archive({"a.xml": b"x" * 99})[:-30]])
def test_damaged_zip_does_not_win(tmp_path, content):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    (tmp_path / "copy" / "zip" / f"{REPORT}.zip").write_bytes(content)
    github = Recorded("runs.json")
    copy = LocalCopy(github, tmp_path / "copy")
    assert copy.damaged == [REPORT]
    path = f"{REPO}/actions/artifacts/{REPORT}/zip"
    assert copy.download(path, 10**6) == github.download(path, 10**6)


def test_other_content_than_github_says(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    other = archive({"a.xml": b"<testsuites/>"})
    (tmp_path / "copy" / "zip" / f"{REPORT}.zip").write_bytes(other)
    github = Recorded("runs.json")
    copy = LocalCopy(github, tmp_path / "copy")
    path = f"{REPO}/actions/artifacts/{REPORT}/zip"
    good = github.download(path, 10**6)
    digest = f"sha256:{hashlib.sha256(good).hexdigest()}"
    assert copy.download(path, 10**6, digest) == good
    assert copy.download(path, 10**6) == other


@pytest.mark.parametrize("content", ["no json", '{"jobs": [{"run_id": 1}]}', "[]"])
def test_jobs_file_that_is_not_of_the_run(tmp_path, content):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    other = sorted((tmp_path / "copy" / "jobs").iterdir())
    target = other[0]
    wrong = content if content != "[]" else other[1].read_text()
    target.write_text(wrong)
    github = Recorded("runs.json")
    copy = LocalCopy(github, tmp_path / "copy")
    path = f"{REPO}/actions/runs/{target.stem}/attempts/1/jobs"
    if path in github.answers:
        assert copy.get(path) == github.get(path)
    else:
        with pytest.raises(NotFound):
            copy.get(path)


def test_missing_copy(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    args = ["collect", "--projects", str(ROOT / "projects.yaml"), "--data", str(tmp_path / "d")]
    assert cli.main([*args, "--copy", str(tmp_path / "none"), "--since", "2026-01-01"]) == 1
    assert "cannot read the copy" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main([*args, "--days", "3", "--since", "2026-01-01"])


def test_runs_of_pull_requests_come_from_github(tmp_path):
    make_copy(tmp_path / "copy", Recorded("runs.json"))
    copy = LocalCopy(Recorded("runs.json"), tmp_path / "copy")
    copy.github.answers = {f"{REPO}/actions/workflows/a.yml/runs": {"workflow_runs": [{"id": 1}]}}
    copy.github.get = lambda path, **params: copy.github.answers[path]
    days = datetime.date(2026, 12, 1), datetime.date(2026, 12, 2)
    assert passed_pull_runs(copy, "tiacsys/bridle", "a.yml", *days) == ([{"id": 1}], False)
