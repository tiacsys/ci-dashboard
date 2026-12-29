# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Convert a test report into the format of a stored run.

A report is untrusted: the author of the tests writes its names and texts, and
its size. Nothing from a report is written to a file system path or is run.
"""

import functools
import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from importlib import resources
from typing import Any
from xml.parsers import expat

import jsonschema

from .text import clean

MAX_ZIP = 20_000_000  # bytes of one artifact
MAX_UNPACKED = 100_000_000
MAX_JSON = 20_000_000  # parsing JSON needs much more memory than its size
MAX_RETRIES = 1000
MAX_JOB_BYTES = 20_000_000  # of the tests of one job in the stored file
MAX_MEMBERS = 1000
MAX_ENTRIES = 200_000  # tests, test cases and skipped tests of one report
NAME = 300  # characters
REASON = 300
STATES = {"passed", "failed", "error", "blocked", "not run", "skipped"}

# A reason can hold paths, host names and user names. To remove them all is not
# reliable. So only the words of twister and the type of an error are stored.
# The list is from the reasons in scripts/pylib/twister of Zephyr.
_KNOWN = sorted(
    (
        "Build Failure",
        "Build failure",
        "CMake build failure",
        "Command line platform filter",
        "Command line testsuite arch filter",
        "Command line testsuite exclude filter",
        "Command line testsuite tag filter",
        "Device issue (Flash error)",
        "Device issue (Flash error?)",
        "Device issue (Flash timeout)",
        "Device issue (Timeout)",
        "Environment",
        "Error during ctest execution",
        "Error during pytest execution",
        "Excluded platform missing key fields",
        "Excluded tags per platform (exclude_tags)",
        "Excluded tags per platform (only_tags)",
        "Failed",
        "Gtest failure",
        "In testsuite arch exclude",
        "In testsuite platform exclude",
        "In testsuite toolchain exclude",
        "In testsuite vendor exclude",
        "Missing required application",
        "Native platform requires Linux",
        "No hardware support",
        "No robot support for the selected platform",
        "No tests collected",
        "Not a selected vendor platform",
        "Not a slow test",
        "Not an emulated platform",
        "Not enough FLASH",
        "Not enough RAM",
        "Not in testsuite arch allow list",
        "Not in testsuite platform allow list",
        "Not in testsuite platform type list",
        "Not in testsuite toolchain allow list",
        "Not in testsuite vendor allow list",
        "Not part of integration platforms",
        "Not part of requested test plan",
        "Not supported by the toolchain",
        "Not under quarantine",
        "Nothing to build",
        "Platform is excluded on command line.",
        "Required app",
        "Required application failed",
        "RunID mismatch",
        "Serial Device Error",
        "Skip filter",
        "Snippet",
        "Test failure",
        "Test scripts not found",
        "Test timeout",
        "Test was built only",
        "Testsuite failed",
        "Testsuite mismatch",
        "Testsuite name filter",
        "Timeout",
        "Timeout during flashing",
        "Unknown Error",
        "Unknown test level",
        "Valgrind error",
        "build: false - not supported on QEMU",
        "build: false - platform mismatch",
        "imgtool overflow",
        "one or more required modules not available",
        "patterns did not match (ordered)",
        "patterns did not match (unordered)",
        "ztest skip",
    ),
    key=len,
    reverse=True,
)
_EXIT = re.compile(r"(?:rc=|Exited with )-?[0-9]{1,10}\b")
# The type of a Python error at the start of a message of pytest.
_TYPE = re.compile(
    r'(?:failed on (?:setup|teardown) with ")?(?:[a-z_]\w*\.)*'
    r"([A-Z]\w{0,60}(?:Error|Exception|Warning|Exit|Interrupt|Expired))\b"
)
# A quarantine reason is a text of the project. It is kept if it has no part
# that looks like a path, a host name, an address or user@host.
_PRIVATE = re.compile(
    r"@|\\|//|(?:^|[\s'\"=:,(\[])/|[A-Za-z]:/|[0-9]{1,3}(?:\.[0-9]{1,3}){3}"
    r"|\.(?:arpa|box|com|corp|de|eu|home|intern|internal|io|lan|local|net|org)\b",
    re.IGNORECASE,
)


@functools.cache
def run_schema() -> jsonschema.Draft202012Validator:
    """The schema of a stored run."""
    schema = resources.files(__package__) / "run.schema.json"
    return jsonschema.Draft202012Validator(json.loads(schema.read_text("utf-8")))


@functools.cache
def job_schema() -> jsonschema.Draft202012Validator:
    """The part of the schema for one job."""
    defs = run_schema().schema["$defs"]
    return jsonschema.Draft202012Validator({"$defs": defs, "$ref": "#/$defs/job"})


class ReportError(Exception):
    """The report cannot be read, or it is too large."""


class _BadTest(Exception):
    """One test of a report cannot be read."""


# What a test of an unexpected form raises.
_FAULTS = (_BadTest, KeyError, TypeError, AttributeError, ValueError)


@dataclass
class Report:
    tests: list[dict[str, Any]] = field(default_factory=list)
    skipped: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # reason, platform
    unknown_states: int = 0
    bad_tests: int = 0  # left out
    entries: int = 0

    def count(self, number: int = 1) -> None:
        self.entries += number
        if self.entries > MAX_ENTRIES:
            raise ReportError(f"more than {MAX_ENTRIES} tests and test cases")

    def skip(self, name: str, platform: str, reason: str) -> None:
        self.count()
        self.skipped.setdefault(reason, {}).setdefault(platform, []).append(name)


def read(archive: bytes) -> Report:
    """Read the reports in the zip file of an artifact."""
    report = Report()
    try:
        for name, data in _members(archive):
            if name.endswith(".json"):
                _twister_json(data, report)
            else:
                _junit(data, report)
    except ReportError:
        raise
    except Exception as error:  # damaged zip, XML or JSON, wrong types, deep nesting
        raise ReportError(f"damaged report ({type(error).__name__})") from None
    if report.bad_tests and not report.entries:
        raise ReportError(f"none of the {report.bad_tests} tests can be read")
    return report


def convert(archive: bytes) -> tuple[dict[str, Any], int]:
    """Return the fields of a job for its report, and the number of unknown states."""
    report = read(archive)
    values: dict[str, Any] = {"tests": report.tests}
    if report.skipped:
        values["skipped"] = report.skipped
    if report.bad_tests:
        values["bad_tests"] = report.bad_tests
    if len(json.dumps(values)) > MAX_JOB_BYTES:
        raise ReportError("too much text")
    job = {"job": "x", "depth": "run", "conclusion": "x", "report": "x"}
    if not job_schema().is_valid(job | values):
        raise ReportError("the converted tests do not fit the schema")
    return values, report.unknown_states


def _members(archive: bytes):
    """Yield the report files. They are only read, never unpacked to disk."""
    if len(archive) > MAX_ZIP:
        raise ReportError("the archive is too large")
    with zipfile.ZipFile(io.BytesIO(archive)) as zip_file:
        infos = zip_file.infolist()
        if len(infos) > MAX_MEMBERS:
            raise ReportError("too many files in the archive")
        for info in infos:
            if info.filename.startswith("/") or ".." in info.filename.split("/"):
                raise ReportError("the archive has a path that leaves its folder")
        # zipfile never returns more than the size in the list of the archive.
        if sum(info.file_size for info in infos) > MAX_UNPACKED:
            raise ReportError("the unpacked archive is too large")

        wanted = [i for i in infos if i.filename.split("/")[-1] == "twister.json"]
        wanted = wanted or [i for i in infos if i.filename.endswith(".xml")]
        if not wanted:
            raise ReportError("no twister.json and no XML file in the archive")
        if any(i.file_size > MAX_JSON for i in wanted if i.filename.endswith(".json")):
            raise ReportError("the JSON report is too large")
        for info in wanted:
            yield info.filename, zip_file.read(info)


def _text(value: object, limit: int = NAME) -> str:
    if not isinstance(value, str) or not value:
        raise _BadTest
    return clean(value, limit)


def _line(value: object) -> str:
    """The first line of a text, or an empty text."""
    if not isinstance(value, str) or not value.strip():
        return ""
    return value.strip().splitlines()[0][:2000]


def _known_words(line: str) -> str:
    if found := _EXIT.match(line):
        return found.group()
    return next((words for words in _KNOWN if line.startswith(words)), "")


def _failure_reason(value: object) -> str:
    """The words of twister, or the type of the error. Else nothing."""
    line = _line(value)
    if words := _known_words(line):
        return words
    if found := _TYPE.match(line):
        return found.group(1)
    return "AssertionError" if line.startswith("assert ") else ""


def _skip_reason(value: object, kind: object = None) -> str:
    line = _line(value)
    if line.startswith("Quarantine: "):
        return "Quarantine" if _PRIVATE.search(line) else clean(line, REASON)
    if words := _known_words(line):
        return words
    return kind if kind in ("pytest.skip", "pytest.xfail") else ""


def _number(value: object) -> float | None:
    """A number that is more than 0, or None. 0 means here that there is no value."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and 0 < number < 1e12 else None


def _whole(value: object) -> int | None:
    """A whole number that is more than 0, or None."""
    number = _number(value)
    return int(number) if number is not None and number.is_integer() else None


def _state(value: object, report: Report) -> str:
    if isinstance(value, str) and value in STATES:
        return value
    if value == "filtered":
        return "skipped"
    report.unknown_states += 1
    return "unknown"


def _twister_json(data: bytes, report: Report) -> None:
    for suite in json.loads(data)["testsuites"]:
        try:
            _suite(suite, report)
        except _FAULTS:
            report.bad_tests += 1


def _suite(suite: dict[str, Any], report: Report) -> None:
    name = _text(suite["name"])
    platform = _text(suite["platform"])
    state = _state(suite.get("status"), report)
    if state == "skipped":
        report.skip(name, platform, _skip_reason(suite.get("reason")))
        return

    report.count()
    test: dict[str, Any] = {"name": name, "platform": platform, "state": state}
    for key, source in (("build_s", "build_time"), ("run_s", "execution_time")):
        if (number := _number(suite.get(source))) is not None:
            test[key] = number
    for key, source in (("flash_b", "used_rom"), ("ram_b", "used_ram")):
        if (size := _whole(suite.get(source))) is not None:
            test[key] = size
    if (retries := _whole(suite.get("retries"))) is not None and retries <= MAX_RETRIES:
        test["retries"] = retries
    if state in ("failed", "error", "blocked") and (reason := _failure_reason(suite.get("reason"))):
        test["reason"] = reason

    cases = []
    for case in suite.get("testcases", []):
        report.count()
        try:
            row = [_text(case["identifier"]), _state(case.get("status"), report)]
            if (number := _number(case.get("execution_time"))) is not None:
                row.append(number)
        except _FAULTS:
            report.bad_tests += 1
            continue
        cases.append(row)
    if cases:
        test["cases"] = cases
    report.tests.append(test)


def _refuse_doctype(*_: object) -> None:
    # Without a document type there are no entities.
    raise ReportError("the XML has a document type")


def _junit(data: bytes, report: Report) -> None:
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _refuse_doctype
    parser.Parse(data, True)

    root = ET.fromstring(data)
    if root.tag not in ("testsuites", "testsuite"):
        raise ReportError("not a JUnit report")
    for suite in root.iter("testsuite"):
        suite_name = suite.get("name", "")
        for case in suite.findall("testcase"):
            try:
                _junit_case(suite_name, case, report)
            except _FAULTS:
                report.bad_tests += 1


def _junit_case(suite: str, case: ET.Element, report: Report) -> None:
    name = case.get("name")
    classname = case.get("classname", "")
    # Twister has one suite for each platform. Other tools have no platform.
    platform = None
    if classname == f"{suite}:{name}":
        platform = _text(suite)
    elif classname:
        name = f"{classname}.{_text(name)}"
    name = _text(name)

    skipped = case.find("skipped")
    failure = case.find("failure")
    error = case.find("error")
    if skipped is not None and failure is None and error is None:
        reason = _skip_reason(skipped.get("message"), skipped.get("type"))
        report.skip(name, platform or "", reason)
        return

    report.count()
    test: dict[str, Any] = {"name": name}
    if platform:
        test["platform"] = platform
    bad = error if error is not None else failure
    test["state"] = "passed" if bad is None else "error" if error is not None else "failed"
    if (number := _number(case.get("time"))) is not None:
        test["run_s"] = number
    # Only the message: the text of the element is the log.
    if bad is not None and (reason := _failure_reason(bad.get("message"))):
        test["reason"] = reason
    report.tests.append(test)
