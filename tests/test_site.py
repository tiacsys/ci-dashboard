# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The files of the API, made from real stored runs of bridle with few tests."""

import datetime
import json
import os
import re

import jsonschema
import pytest

from cidashboard import cli, nights, pulls, site
from cidashboard.collect import Result
from cidashboard.github import GitHubError

from .conftest import FIXTURES, ROOT
from .test_nights import AFFIRMATRIX, BRIDLE, fixture, later
from .test_pulls import Pulls

NOW = datetime.datetime(2027, 1, 10, tzinfo=datetime.UTC)
# The fields of v1: of the schemas, and of real files. Add new ones with UPDATE_API=1.
# Never remove or change one.
FROZEN = FIXTURES.parent / "api-v1-fields.json"
OUTPUT = FIXTURES.parent / "api-v1-output.json"


def store(data, runs) -> None:
    folder = data / "runs" / "bridle" / "2026-12"
    folder.mkdir(parents=True, exist_ok=True)
    for run in runs:
        (folder / f"{run['run']}-{run['attempt']}.json").write_text(json.dumps(run))


def store_pulls(data, more: int = 0) -> list[dict]:
    """Store the checks of three real pull requests of bridle, and `more` copies of one."""
    result = Result()
    pulls.collect_pulls([BRIDLE], Pulls(), data, datetime.date(2026, 5, 1), result)
    assert result.pulls == {"bridle": 3} and not result.warnings
    files = pulls.pull_files(data, "bridle")
    records = [json.loads(file.read_text("utf-8")) for file in files]
    for number in range(1, more + 1):
        record = json.loads(json.dumps(records[0])) | {"pr": number}
        for run in record["runs"]:
            run["started"] = run["started"].replace("2026", "2025")
        (files[0].parent / f"{number}-{record['commit']}.json").write_text(json.dumps(record))
    return records


@pytest.fixture
def built(tmp_path):
    runs = fixture("good", "no-test")
    hil = next(r for r in runs if r["workflow"] == "qa-integration-hil.yml" and r["run"] > 5e10)
    hil["jobs"][0]["tests"][0] |= {"state": "failed", "reason": "Timeout"}
    store(tmp_path / "data", runs)
    store_pulls(tmp_path / "data")
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    return tmp_path / "site" / "api" / "v1"


def read(path):
    return json.loads(path.read_text("utf-8"))


def schema_name(file) -> str:
    if file.name == "nights-30.json":
        return "nights"
    if file.parent.name in ("runs", "tests"):
        return {"runs": "run", "tests": "test"}[file.parent.name]
    return file.stem


def test_each_file_fits_its_schema(built):
    files = [f for f in built.rglob("*.json") if f.parent.name != "schema"]
    assert {schema_name(f) for f in files} == set(site.SCHEMAS)
    for file in files:
        schema = read(built / "schema" / f"{schema_name(file)}.schema.json")
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(read(file), schema)


def undeclared(value, schema, path=""):
    """Fields of a file that its schema does not name."""
    for option in schema.get("anyOf", []):
        if option.get("type") != "null":
            schema = option
    if isinstance(value, list):
        for item in value:
            yield from undeclared(item, schema.get("items", {}), path + "[]")
    elif isinstance(value, dict):
        known = schema.get("properties", {})
        other = schema.get("additionalProperties")
        for key, item in value.items():
            if key in known:
                yield from undeclared(item, known[key], f"{path}.{key}")
            elif isinstance(other, dict):
                yield from undeclared(item, other, f"{path}.*")
            else:
                yield f"{path}.{key}"


def test_no_field_without_description(built):
    for file in built.rglob("*.json"):
        name = schema_name(file)
        if file.parent.name != "schema" and name != "run":
            schema = read(built / "schema" / f"{name}.schema.json")
            assert list(undeclared(read(file), schema)) == [], file


def fields(schema, root, path):
    """Each field of a schema with its type and if it is always there."""
    if "$ref" in schema:
        yield from fields(root["$defs"][schema["$ref"].rsplit("/", 1)[1]], root, path)
        return
    for number, option in enumerate(schema.get("anyOf", [])):
        yield from fields(option, root, f"{path}|{number}")
    kind = {key: schema[key] for key in ("type", "const", "enum", "format") if key in schema}
    yield path, kind
    required = set(schema.get("required", []))
    for key, value in schema.get("properties", {}).items():
        for found, kind in fields(value, root, f"{path}.{key}"):
            if found == f"{path}.{key}":
                kind = kind | {"required": key in required}
            yield found, kind
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            yield from fields(schema[key], root, f"{path}.{key}")


def test_no_field_of_v1_disappears_or_changes():
    now = {
        path: kind
        for name in site.SCHEMAS
        for path, kind in fields(site._schema(name), site._schema(name), name)
    }
    if os.environ.get("UPDATE_API"):
        FROZEN.write_text(json.dumps(now, indent=0, sort_keys=True) + "\n")
    frozen = read(FROZEN)
    assert {path: now.get(path) for path in frozen} == frozen
    assert set(now) == set(frozen), "new fields: run the tests once with UPDATE_API=1"


def rich(tmp_path):
    """A site in which each field of v1 occurs."""
    runs = fixture("before-gap", "good", "no-test")
    good = [run for run in runs if run["created"].startswith("2026-12-17")]
    jobs = {job["job"]: job for run in good for job in run["jobs"]}
    memory = {"flash_b": 1, "ram_b": 2, "retries": 1, "build_s": 1.5}
    jobs["samples"]["tests"][0] |= memory
    jobs["apps"]["copied"] = True
    # A test with a result in the good night that a later night skips.
    skips = next(job for run in runs[-4:] for job in run["jobs"] if job["job"] == "acceptance")
    reason, by_platform = next(iter(skips["skipped"].items()))
    platform, names = next(iter(by_platform.items()))
    jobs["acceptance"]["tests"].append({"name": names[0], "platform": platform, "state": "passed"})
    hil = next(run for run in runs[-4:] if run["workflow"] == "qa-integration-hil.yml")
    hil["jobs"][0]["tests"][0] |= {"state": "failed", "reason": "Timeout"}
    # A red job with only passed tests, and a newer night that still runs.
    apps = next(job for run in runs[-4:] for job in run["jobs"] if job["job"] == "apps")
    apps |= {"conclusion": "failure", "failed_step": "Post Clean", "copied": True}
    apps["tests"][0]["build_s"] = 1.0
    lead = json.loads(json.dumps(good[0])) | {"run": 7, "created": "2027-01-09T09:00:00Z"}
    lead |= {"ended": "2027-01-09T10:00:00Z", "planned": "2027-01-09T01:00:00Z"}
    # Enough nights for the usual range, then a night with unusual values.
    earlier = [run for days in range(-14, -2) for run in later(good, days)]
    last_runs = [run for run in runs if run["created"].startswith("2026-12-22")]
    jobs = {job["job"]: job for run in last_runs for job in run["jobs"]}
    jobs["hil"]["ci_s"] *= 3
    jobs["hil"]["wait_s"] = 100_000
    jobs["hil"]["tests"][1]["run_s"] *= 5
    next(run for run in last_runs if "planned" in run)["planned"] = "2026-12-20T01:00:00Z"
    store(tmp_path / "data", [*earlier, *runs, lead])
    record = store_pulls(tmp_path / "data", more=14)[0]
    record["runs"][0]["jobs"][0]["copied"] = True
    (tmp_path / "data" / "pulls" / "bridle" / f"465-{record['commit']}.json").write_text(
        json.dumps(record)
    )
    times = {"bridle": "2027-01-09T23:00:00Z"}
    (tmp_path / "data" / "collected.json").write_text(json.dumps(times))
    now = datetime.datetime(2027, 1, 10, tzinfo=datetime.UTC)
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", now, {})
    return tmp_path / "site" / "api" / "v1"


def present(value, schema, path):
    """Each field of a file with the type of its value."""
    for option in schema.get("anyOf", []):
        if option.get("type") != "null":
            schema = option
    yield f"{path}:{type(value).__name__}"
    if isinstance(value, list):
        for item in value:
            # The fields of a skipped test are promises of their own.
            state = "(skipped)" if isinstance(item, dict) and item.get("state") == "skipped" else ""
            yield from present(item, schema.get("items", {}), f"{path}[]{state}")
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in schema.get("properties", {}):
                yield from present(item, schema["properties"][key], f"{path}.{key}")
            else:
                other = schema.get("additionalProperties")
                yield from present(item, other if isinstance(other, dict) else {}, f"{path}.*")


def test_no_field_of_v1_disappears_from_the_files(tmp_path):
    root = rich(tmp_path)
    found = set()
    for file in root.rglob("*.json"):
        name = schema_name(file)
        if file.parent.name != "schema" and name != "run":
            schema = read(root / "schema" / f"{name}.schema.json")
            jsonschema.validate(read(file), schema)
            found |= set(present(read(file), schema, name))
    # The files of the fixtures must have each field that a schema names.
    seen = {path.split(":")[0].replace("(skipped)", "") for path in found}
    for name in site.SCHEMAS:
        if name != "run":
            schema = site._schema(name)
            named = {path for path, _ in fields(schema, schema, name) if "|" not in path}
            named = {path.replace(".items", "[]") for path in named}
            named = {path.replace(".additionalProperties", ".*") for path in named}
            assert named - seen == set()
    if os.environ.get("UPDATE_API"):
        OUTPUT.write_text(json.dumps(sorted(found), indent=0) + "\n")
    frozen = set(read(OUTPUT))
    assert frozen - found == set()
    assert found - frozen == set(), "new fields: run the tests once with UPDATE_API=1"


def test_depth_and_no_sum_over_depths(built):
    index = read(built / "index.json")
    assert set(index["depths"]) == {"configure", "build", "run"}
    recent = index["projects"][0]["recent"]
    assert recent[0]["passed_by_depth"] == {"configure": 2, "build": 6, "run": 2}
    night = read(built / "bridle" / "nights.json")["nights"][0]
    assert [job["depth"] for job in night["jobs"].values()] == [
        "configure",
        "build",
        "build",
        "build",
        "run",
    ]
    listed = read(built / "bridle" / "tests.json")["tests"]
    assert {test["depth"] for test in listed} == {"configure", "build", "run"}


def test_last_state_of_a_test_has_its_date(built):
    latest = read(built / "bridle" / "latest.json")
    listed = read(built / "bridle" / "tests.json")["tests"]
    # samples did not run in the newest night: its tests keep the date of the good night.
    old = [test for test in listed if test["last_date"] == "2026-12-17"]
    assert old and latest["date"] == "2026-12-22"
    assert all(test["last_state"] == "passed" for test in old)
    assert all("state" not in test and "night" not in test for test in listed)


def test_time_of_collection_and_of_the_good_night(tmp_path):
    root = rich(tmp_path)
    latest = read(root / "bridle" / "latest.json")
    [project] = read(root / "index.json")["projects"]
    for values in (latest, project):
        assert values["collected"] == "2027-01-09T23:00:00Z"
        assert values["last_good_date"] == "2026-12-17"
    assert len(read(root / "bridle" / "nights-30.json")["nights"]) == 16


def test_tests_that_differ_in_case_get_their_own_files(tmp_path, monkeypatch):
    files = [site.history_file(name, "") for name in ("test_a", "test_A", "Test_a")]
    assert len({file.casefold() for file in files}) == 3

    # A name that looks like a name with a hash gets its own hash.
    hashed = site.history_file("test_A", "")
    assert site.history_file(hashed.removesuffix(".json"), "") != hashed


def two_projects(tmp_path, monkeypatch, broken) -> tuple[site.Built, object]:
    """Build bridle and affirmatrix; `broken(name)` says which test names fail."""
    real = site.history_file

    def fail(name, platform):
        if broken(name):
            raise OSError("crafted")
        return real(name, platform)

    monkeypatch.setattr(site, "history_file", fail)
    runs = fixture("good", "no-test")
    newest = next(r for r in runs if r["workflow"] == "qa-integration-hil.yml" and r["run"] > 5e10)
    newest["jobs"][0]["tests"][0]["name"] = "crafted"
    store(tmp_path / "data", runs)
    built = site.build([BRIDLE, AFFIRMATRIX], tmp_path / "data", tmp_path / "site", NOW, {})
    return built, tmp_path / "site" / "api" / "v1"


def test_newest_data_of_a_broken_project_is_left_out(tmp_path, monkeypatch):
    built, root = two_projects(tmp_path, monkeypatch, lambda name: name == "crafted")
    assert [p for p in built.problems if "since 2026-12-22 are left out" in p]
    bridle, affirmatrix = read(root / "index.json")["projects"]
    assert (bridle["incomplete"], bridle["date"]) == (True, "2026-12-17")
    assert not affirmatrix["incomplete"]
    latest = read(root / "bridle" / "latest.json")
    # The dates of the days that are left out are not called missing.
    assert latest["incomplete"]
    assert latest["missing_dates"] == ["2026-12-18", "2026-12-19", "2026-12-20"]
    assert not list((root / "bridle" / "runs").glob("50999*"))


def test_broken_project_does_not_stop_the_others(tmp_path, monkeypatch):
    real = nights.nights

    def fail(project, *args):
        if project.name == "bridle":
            raise KeyError("crafted")
        return real(project, *args)

    monkeypatch.setattr(nights, "nights", fail)
    store(tmp_path, fixture("good"))
    built = site.build([BRIDLE, AFFIRMATRIX], tmp_path, tmp_path / "site", NOW, {})
    assert [p for p in built.problems if p.startswith("bridle: left out completely")]
    root = tmp_path / "site" / "api" / "v1"
    assert [p["project"] for p in read(root / "index.json")["projects"]] == ["affirmatrix"]
    assert not (root / "bridle").exists()


def test_broken_file_is_left_out(tmp_path, capsys):
    store(tmp_path / "data", fixture("good"))
    (tmp_path / "data" / "runs" / "bridle" / "2026-12" / "1-1.json").write_text("{")
    (tmp_path / "data" / "collected.json").write_text("[")
    args = ["site", "--projects", str(ROOT / "projects.yaml"), "--data", str(tmp_path / "data")]
    assert cli.main([*args, "--out", str(tmp_path / "site")]) == 2
    out = capsys.readouterr().out
    assert "1-1.json is left out" in out and "cannot read collected.json" in out
    assert read(tmp_path / "site" / "api" / "v1" / "index.json")["projects"][0]["state"] == "passed"


def test_passed_without_run_time_in_a_run_job_is_not_run(tmp_path):
    runs = fixture("good")
    hil = next(r for r in runs if r["workflow"] == "qa-integration-hil.yml")
    del hil["jobs"][0]["tests"][0]["run_s"]
    name, platform = (hil["jobs"][0]["tests"][0][key] for key in ("name", "platform"))
    store(tmp_path / "data", runs)
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    root = tmp_path / "site" / "api" / "v1" / "bridle"
    tests = read(root / "tests.json")["tests"]
    [listed] = [t for t in tests if (t["name"], t.get("platform")) == (name, platform)]
    assert listed["last_state"] == "not run"
    assert read(root / listed["file"])["nights"][0]["state"] == "not run"
    run = read(root / "runs" / f"{hil['run']}-1.json")
    assert run["jobs"][0]["tests"][0]["state"] == "not run"


class Visibility:
    def __init__(self, answer):
        self.answer = answer

    def get(self, path, **params):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer[path]


def repos(bridle: str) -> dict:
    return {
        f"/repos/tiacsys/{name}": {
            "visibility": visibility,
            "private": visibility != "public",
            "full_name": f"tiacsys/{name}",
        }
        for name, visibility in (("bridle", bridle), ("affirmatrix", "public"))
    }


@pytest.mark.parametrize(
    "answer, code, published",
    [
        (repos("public"), 0, ["affirmatrix", "bridle"]),
        (repos("private"), 0, ["affirmatrix"]),
        (GitHubError("HTTP 500"), 1, None),
    ],
    ids=["public", "private now", "no answer"],
)
def test_only_public_projects_are_published(tmp_path, monkeypatch, answer, code, published):
    monkeypatch.setattr(cli, "_client", lambda: Visibility(answer))
    store(tmp_path / "data", fixture("good"))
    out = tmp_path / "site"
    args = ["site", "--projects", str(ROOT / "projects.yaml"), "--ask-visibility"]
    assert cli.main([*args, "--data", str(tmp_path / "data"), "--out", str(out)]) == code
    if published is None:
        assert not out.exists()
    else:
        index = read(out / "api" / "v1" / "index.json")
        assert sorted(p["project"] for p in index["projects"]) == published
        assert (out / "api" / "v1" / "bridle").exists() == ("bridle" in published)


def test_latest_night(built):
    latest = read(built / "bridle" / "latest.json")
    assert (latest["night"], latest["state"], latest["date"]) == (
        50999048427,
        "failed",
        "2026-12-22",
    )
    assert latest["last_good_night"] == 49995986839
    samples = latest["jobs"]["samples"]
    assert (samples["since_night"], samples["nights_in_state"]) == (50999048427, 1)
    assert samples["run_url"].endswith(f"/actions/runs/{samples['run']}")
    assert (built / "bridle" / samples["run_file"]).is_file()
    [failure] = latest["jobs"]["hil"]["failures"]
    assert failure["reason"] == "Timeout"
    history = read(built / "bridle" / failure["file"])
    assert [(n["date"], n["state"]) for n in history["nights"]] == [
        ("2026-12-17", "passed"),
        ("2026-12-22", "failed"),
    ]


def test_index_leads_to_all_files(built):
    [project] = read(built / "index.json")["projects"]
    assert set(project["problems"]) == {"samples", "upstream", "hil"}
    assert [night["state"] for night in project["recent"]] == ["passed", "failed"]
    for key in ("latest", "nights", "tests"):
        assert (built / project[key]).is_file()
    for test in read(built / project["tests"])["tests"]:
        assert (built / "bridle" / test["file"]).is_file()


def test_project_without_runs(tmp_path):
    site.build([BRIDLE], tmp_path, tmp_path / "site", NOW, {})
    root = tmp_path / "site" / "api" / "v1"
    assert read(root / "index.json")["projects"][0]["state"] is None
    assert read(root / "bridle" / "latest.json")["night"] is None


def test_hidden_run_is_not_published(tmp_path):
    store(tmp_path, fixture("good", "no-test"))
    site.build([BRIDLE], tmp_path, tmp_path / "site", NOW, {("bridle", 50999048427): "broken"})
    text = "".join(f.read_text() for f in (tmp_path / "site").rglob("*.json"))
    assert '"run":50999048427' not in text and '"night":50999048427' not in text


@pytest.mark.parametrize(
    "name, platform, file",
    [
        ("a.b-c_d", "native_sim/native/64", "a.b-c_d@native_sim~native~64.json"),
        ("a.b", "", "a.b.json"),
    ],
)
def test_file_of_a_test(name, platform, file):
    assert site.history_file(name, platform) == file


def test_no_name_leaves_the_folder_or_shares_a_file():
    names = [
        ("../../x", ""),
        (".hidden", ""),
        ("a b", ""),
        ("a_b", ""),
        ("a/b", ""),
        ("a~b", ""),
        ("a@p", ""),
        ("a", "p"),
        ("t[0]", ""),
        ("t_0_", ""),
        ("\u00e4" * 400, ""),
        ("x" * 400, ""),
        ("x" * 401, ""),
        ("", ""),
    ]
    files = [site.history_file(*name) for name in names]
    assert len({file.lower() for file in files}) == len(files)
    for file in files:
        assert re.fullmatch(r"[A-Za-z0-9_~-][A-Za-z0-9._~@-]*", file)
        assert len(file) < 200


def test_command(tmp_path, capsys):
    store(tmp_path / "data", fixture("good"))
    out = tmp_path / "site"
    args = ["site", "--projects", str(ROOT / "projects.yaml"), "--out", str(out)]
    assert cli.main([*args, "--data", str(tmp_path / "none")]) == 1
    assert cli.main([*args, "--data", str(tmp_path / "data")]) == 0
    assert (out / "api" / "v1" / "index.json").is_file()
    assert cli.main([*args, "--data", str(tmp_path / "data")]) == 1
    assert "is not empty" in capsys.readouterr().out


def test_a_failure_counts_if_two_jobs_have_the_test(tmp_path):
    runs = fixture("good")
    jobs = [job for run in runs for job in run["jobs"] if job["job"] in ("samples", "upstream")]
    test = {"name": "same", "platform": "p", "build_s": 1.0}
    jobs[0]["tests"].append(test | {"state": "failed"})
    jobs[1]["tests"].append(test | {"state": "passed"})
    for order in (jobs, jobs[::-1]):
        order[0]["tests"][-1]["state"], order[1]["tests"][-1]["state"] = "failed", "passed"
        out = tmp_path / order[0]["job"]
        store(out / "data", runs)
        site.build([BRIDLE], out / "data", out, NOW, {})
        tests = read(out / "api" / "v1" / "bridle" / "tests.json")["tests"]
        assert next(t for t in tests if t["name"] == "same")["last_state"] == "failed"


def test_a_job_without_a_test_that_ran_counts_0():
    jobs = {
        "tests": {"depth": "run", "state": "passed", "passed": 3},
        "samples": {"depth": "build", "state": "no-test-ran"},
        "hil": {"depth": "configure", "state": "no-report"},
    }
    assert site._passed({"jobs": jobs}) == {"run": 3, "build": 0}


def test_times_of_pull_requests(built):
    file = built / "bridle" / "prs.json"
    [first, second, third] = read(file)["prs"]
    assert [row["pr"] for row in (first, second, third)] == [684, 579, 465]
    assert {key: value for key, value in first.items() if key != "jobs"} == {
        "pr": 684,
        "title": "ci: skip the MCXL255 libraries of hal_nxp",
        "commit": "c62592b7",
        "date": "2026-12-29",
        "started": "2026-12-29T12:17:12Z",
        "total_s": 2121,
        "wait_s": 681,
        "run_s": 1440,
        "last": {"workflow": "QA Acceptance Test", "job": "Run integration tests for shields"},
    }
    assert "steps" not in first["jobs"][0]
    [project] = read(built / "index.json")["projects"]
    assert project["prs"] == "bridle/prs.json"
    # Two earlier values say nothing.
    assert project["times"]["pr_total"] == {
        "now_s": 1899,
        "longer": False,
        "count": 3,
        "before": 0,
    }


def test_project_without_pull_requests_has_no_numbers(tmp_path):
    store(tmp_path / "data", fixture("good"))
    built = site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    assert built.problems == []
    root = tmp_path / "site" / "api" / "v1"
    [project] = read(root / "index.json")["projects"]
    assert "prs" not in project and list(project["times"]) == ["night"]
    assert not (root / "bridle" / "prs.json").exists()


def test_hidden_run_hides_the_checks(tmp_path):
    store(tmp_path / "data", fixture("good"))
    store_pulls(tmp_path / "data")
    hidden = {("bridle", 52518754017): "crafted"}
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, hidden)
    rows = read(tmp_path / "site" / "api" / "v1" / "bridle" / "prs.json")["prs"]
    assert [row["pr"] for row in rows] == [579, 465]


def test_broken_file_of_a_pull_request_is_left_out(tmp_path):
    store(tmp_path / "data", fixture("good"))
    store_pulls(tmp_path / "data")
    (tmp_path / "data" / "pulls" / "bridle" / "579-29a5a05a.json").write_text('{"pr": 1}')
    built = site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    assert built.problems == ["bridle: 579-29a5a05a.json is left out (ValidationError)"]
    rows = read(tmp_path / "site" / "api" / "v1" / "bridle" / "prs.json")["prs"]
    assert [row["pr"] for row in rows] == [684, 465]


def test_copied_job_has_no_start(tmp_path):
    rows = read(rich(tmp_path) / "bridle" / "nights.json")["nights"]
    stored = [job for row in rows for job in row["jobs"].values() if "ci_s" in job]
    assert {"copied" in job for job in stored} == {True, False}
    assert all(("copied" in job) != ("start_s" in job) for job in stored)


def test_times_of_a_night(built):
    [good, red] = read(built / "bridle" / "nights.json")["nights"]
    starts = [job["start_s"] for job in good["jobs"].values()]
    assert starts[0] == 0 and starts == sorted(starts)
    # From the planned start to the end of the last job.
    delay = good["start_delay_s"]
    ends = [job["start_s"] + job["wait_s"] + job["ci_s"] for job in good["jobs"].values()]
    assert abs(good["duration_s"] - delay - max(ends)) < 60
    assert good["stopped_early"] == []
    assert red["stopped_early"] == ["samples", "upstream"]
    latest = read(built / "bridle" / "latest.json")
    assert (latest["duration_s"], latest["stopped_early"]) == (
        red["duration_s"],
        red["stopped_early"],
    )
    assert latest["jobs"]["samples"]["start_s"] == red["jobs"]["samples"]["start_s"]
    [project] = read(built / "index.json")["projects"]
    assert project["times"]["night"]["now_s"] == red["duration_s"]


def test_attempt_of_a_job_finds_the_file_of_a_repeated_run(tmp_path):
    runs = fixture("good")
    again = json.loads(json.dumps(runs[0])) | {"attempt": 2}
    store(tmp_path / "data", [*runs, again])
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    root = tmp_path / "site" / "api" / "v1" / "bridle"
    [night] = read(root / "nights.json")["nights"]
    attempts = {(job["run"], job["attempt"]) for job in night["jobs"].values()}
    assert attempts == {(run["run"], 2 if run is runs[0] else 1) for run in runs}
    assert all((root / "runs" / f"{run}-{attempt}.json").is_file() for run, attempt in attempts)


def test_unknown_stop_is_left_out(tmp_path):
    runs = fixture("good")
    upstream = next(job for run in runs for job in run["jobs"] if job["job"] == "upstream")
    for key in ("failed_step", "test_step", "report", "tests", "skipped"):
        upstream.pop(key, None)
    store(tmp_path / "data", runs)
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    root = tmp_path / "site" / "api" / "v1"
    [night] = read(root / "bridle" / "nights.json")["nights"]
    latest = read(root / "bridle" / "latest.json")
    [project] = read(root / "index.json")["projects"]
    for values in (night, latest):
        assert "duration_s" in values and "stopped_early" not in values
    assert "stopped_early" not in project["times"]["night"]
