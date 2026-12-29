# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import json
import xml.etree.ElementTree as ET

import pytest

from cidashboard import reports

from .conftest import REPORTS, archive


def read(name: str, member: str | None = None) -> reports.Report:
    return reports.read(archive({member or name: (REPORTS / name).read_bytes()}))


def number_of_tests(report: reports.Report) -> int:
    skipped = sum(len(names) for by in report.skipped.values() for names in by.values())
    return len(report.tests) + skipped


def check_schema(report: reports.Report) -> None:
    values = {"job": "a", "depth": "run", "conclusion": "success", "report": "a"}
    reports.job_schema().validate(values | {"tests": report.tests, "skipped": report.skipped})


@pytest.mark.parametrize("name", ["twister-acceptance.xml", "twister-failed.xml", "pytest.xml"])
def test_all_tests_of_a_junit_report(name):
    report = read(name)
    assert number_of_tests(report) == len(ET.parse(REPORTS / name).findall(".//testcase"))
    check_schema(report)


def test_twister_xml():
    report = read("twister-acceptance.xml")
    first = report.tests[0]
    assert first["platform"] == "xiao_rp2350/rp2350a/m33_0/bbe" or "/" in first["platform"]
    assert ":" not in first["name"] and first["state"] == "passed"
    [reason] = [r for r in report.skipped if "grove.base): invalid board/shield" in r]
    assert reason.startswith("Quarantine: ")
    assert reason.endswith("condition.")


def test_failed_test_has_a_reason_but_no_log():
    report = read("twister-failed.xml")
    [failed] = [test for test in report.tests if test["state"] == "failed"]
    assert failed["reason"] == "rc=1"
    assert "log" not in json.dumps(report.tests)


def test_pytest():
    report = read("pytest.xml", "results.xml")
    assert report.tests[0] == {
        "name": "tests.specification.test_case_configuration."
        "test_a_configuration_without_a_schema_version_is_refused",
        "state": "passed",
        "run_s": 0.004,
    }
    # The message of a skip is free text. Only its kind is kept.
    assert list(report.skipped) == ["pytest.skip"]
    assert list(report.skipped["pytest.skip"]) == [""]


def test_twister_json():
    report = read("twister.json", "twister-out/twister.json")
    source = json.loads((REPORTS / "twister.json").read_text())["testsuites"]
    assert number_of_tests(report) == len(source)
    assert sum(len(t.get("cases", [])) for t in report.tests) == sum(
        len(s["testcases"]) for s in source
    )
    states = [test["state"] for test in report.tests]
    assert states == ["passed", "passed", "failed", "error", "not run", "passed"]
    failed, built = report.tests[2], report.tests[4]
    assert (failed["reason"], failed["build_s"], failed["run_s"]) == ("Timeout", 21.57, 59.93)
    # A time of 0 means that there is no value.
    assert "run_s" not in built and built["build_s"] == 13.08
    assert failed["cases"][0][1:] == ["blocked"]
    assert "retries" not in failed and "flash_b" not in failed
    assert "a line of the log" not in json.dumps(report.tests)
    check_schema(report)


def suite(**changes) -> dict:
    return {"name": "a.b", "platform": "native_sim", "status": "passed", "testcases": []} | changes


def twister(*suites: dict) -> reports.Report:
    return reports.read(archive({"twister.json": json.dumps({"testsuites": list(suites)})}))


def test_sizes_and_retries():
    [test] = twister(suite(used_rom=79580, used_ram=23680, retries=2)).tests
    assert (test["flash_b"], test["ram_b"], test["retries"]) == (79580, 23680, 2)


def test_skipped_suites_are_grouped_by_reason():
    report = twister(
        suite(status="skipped", reason="Skip filter"),
        suite(name="c", status="filtered", reason="Skip filter"),
    )
    assert report.skipped == {"Skip filter": {"native_sim": ["a.b", "c"]}}


def test_unknown_state():
    report = twister(suite(status="excellent"), suite(name="c", status=None))
    assert [test["state"] for test in report.tests] == ["unknown", "unknown"]
    assert report.unknown_states == 2


@pytest.mark.parametrize("value", ["nan", "inf", "-1", "x", True, None, [1], 10**400])
def test_bad_number(value):
    [test] = twister(suite(build_time=value)).tests
    assert "build_s" not in test


def test_html_and_control_characters():
    report = twister(suite(name="<script>\x1b[31m\n::error::x\u202e", status="failed"))
    assert report.tests[0]["name"] == "<script> [31m ::error::x "


def test_long_texts():
    long = suite(name="a" * 1000, status="skipped", reason="Quarantine: " + "b " * 500)
    report = twister(long)
    [(reason, by_platform)] = report.skipped.items()
    assert len(reason) == 300 and len(by_platform["native_sim"][0]) == 300


@pytest.mark.parametrize(
    ("reason", "stored"),
    [
        ("Timeout", "Timeout"),
        ("Timeout during flashing", "Timeout during flashing"),
        ("rc=1", "rc=1"),
        ("rc=1 on build-host.example.com", "rc=1"),
        ("Exited with -11", "Exited with -11"),
        ("Build failure - error in /home/someone/a.c", "Build failure"),
        ("Missing required application /opt/x", "Missing required application"),
        ("ValueError: no file \\\\server\\share", "ValueError"),
        ("subprocess.TimeoutExpired: Command 'ssh user@host'", "TimeoutExpired"),
        ('failed on setup with "OSError: //server/a"', "OSError"),
        ("assert 'C:\\Users\\someone' == ''", "AssertionError"),
        ("cannot reach build-host.example.com", None),
        ("/home/someone/secret failed", None),
    ],
)
def test_only_known_words_of_a_reason_are_stored(reason, stored):
    [test] = twister(suite(status="failed", reason=reason)).tests
    assert test.get("reason") == stored


@pytest.mark.parametrize(
    "text",
    [
        "Quarantine: see /home/someone/list.yaml",
        "Quarantine: (C:/Users/someone)",
        "Quarantine: //server/share",
        "Quarantine: \\\\server\\share",
        "Quarantine: broken on build-host.example.lan",
        "Quarantine: ask someone@example.org",
        "Quarantine: the board at 192.168.1.20 is off",
    ],
)
def test_quarantine_reason_with_a_private_part(text):
    report = twister(suite(status="skipped", reason=text))
    assert list(report.skipped) == ["Quarantine"]


def test_quarantine_reason():
    text = "Quarantine: boards(sysbuild:true): invalid board/shield condition, see bridle.a.b"
    assert list(twister(suite(status="skipped", reason=text)).skipped) == [text]


def test_bad_tests_are_left_out():
    good = suite(testcases=[{"status": "passed"}, {"identifier": "x", "status": "passed"}])
    report = twister(good, {"platform": "a"}, "text", suite(name=""))
    assert [test["name"] for test in report.tests] == ["a.b"]
    assert report.tests[0]["cases"] == [["x", "passed"]]
    assert report.bad_tests == 4


def test_bad_test_in_junit():
    xml = '<testsuite><testcase classname="c"/><testcase name="b"/></testsuite>'
    report = reports.read(archive({"a.xml": xml}))
    assert [test["name"] for test in report.tests] == ["b"]
    assert report.bad_tests == 1


@pytest.mark.parametrize("value", [1.5, "12.5", 0, -1, "x", True])
def test_size_that_is_not_a_whole_number(value):
    [test] = twister(suite(used_rom=value, used_ram=value)).tests
    assert "flash_b" not in test and "ram_b" not in test


@pytest.mark.parametrize("value", [0, 1.5, 1001, 10**11])
def test_retries_out_of_range(value):
    assert "retries" not in twister(suite(retries=value)).tests[0]


def test_report_with_memory_sizes():
    report = read("twister-memory.json", "twister.json")
    assert report.bad_tests == report.unknown_states == 0
    built = [test for test in report.tests if test["platform"] == "mps2/an385"]
    assert (built[0]["flash_b"], built[0]["ram_b"]) == (167288, 53432)
    assert all("flash_b" not in test for test in report.tests if test not in built)
    check_schema(report)


def test_json_that_is_too_large(monkeypatch):
    monkeypatch.setattr(reports, "MAX_JSON", 10)
    assert "JSON report is too large" in bad({"twister.json": '{"testsuites": []}'})
    assert reports.read(archive({"a.xml": "<testsuite>          </testsuite>"})).tests == []


def bad(files: dict[str, bytes | str]) -> str:
    with pytest.raises(reports.ReportError) as raised:
        reports.read(archive(files))
    return str(raised.value)


@pytest.mark.parametrize(
    "files",
    [
        {"twister.json": "{"},
        {"twister.json": "[]"},
        {"twister.json": '{"testsuites": [{"name": 1, "platform": "a"}]}'},
        {"twister.json": "[" * 100_000},
        {"a.xml": "<testsuites><testsuite>"},
        {"a.xml": "<html/>"},
        {"a.xml": '<testsuite><testcase classname="a"/></testsuite>'},  # no test can be read
        {"a.log": "text"},
        {},
    ],
)
def test_damaged_report(files):
    assert bad(files)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_with_entities(encoding):
    text = f'<?xml version="1.0" encoding="{encoding}"?>'
    text += '<!DOCTYPE t [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;">]>'
    text += '<testsuite><testcase name="&b;"/></testsuite>'
    assert "document type" in bad({"a.xml": text.encode(encoding)})


@pytest.mark.parametrize("name", ["../a.xml", "a/../../b.xml", "/etc/a.xml"])
def test_path_that_leaves_the_folder(name):
    assert "leaves its folder" in bad({name: "<testsuite/>"})


def test_too_large(monkeypatch):
    monkeypatch.setattr(reports, "MAX_UNPACKED", 1000)
    assert "unpacked" in bad({"a.xml": " " * 1001})
    monkeypatch.setattr(reports, "MAX_ZIP", 10)
    assert "archive is too large" in bad({"a.xml": "<testsuite/>"})


def test_too_many_tests_and_files(monkeypatch):
    monkeypatch.setattr(reports, "MAX_ENTRIES", 1)
    assert "more than 1" in bad(
        {"a.xml": '<testsuite><testcase name="a"/><testcase name="b"/></testsuite>'}
    )
    monkeypatch.setattr(reports, "MAX_MEMBERS", 1)
    assert "too many files" in bad({"a.xml": "", "b.xml": ""})


def test_all_xml_files_of_an_archive_count():
    one = '<testsuite><testcase name="a"/></testsuite>'
    assert (
        number_of_tests(reports.read(archive({"a/t.xml": one, "b/t.xml": one, "t.log": ""}))) == 2
    )
