# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The start page: its calculations with node, the page itself in Chromium."""

import datetime
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import threading

import jsonschema
import pytest

from cidashboard import site

from .conftest import ROOT
from .test_nights import AFFIRMATRIX, BRIDLE, fixture
from .test_site import read, store

NODE = shutil.which("node")
BROWSER = next(
    filter(None, map(shutil.which, ["chromium-browser", "chromium", "google-chrome"])), None
)
# In CI a program that is not there is an error, not a skip.
CI = bool(os.environ.get("CI"))
needs_node = pytest.mark.skipif(not (NODE or CI), reason="no node")
needs_browser = pytest.mark.skipif(not ((NODE and BROWSER) or CI), reason="no node or no Chromium")
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src data:; base-uri 'none'; form-action 'none'"
)
HOSTILE = "<img src=x onerror=alert(1)> {{ 7*7 }}"


@needs_node
def test_calculations():
    assert NODE, "no node"
    done = subprocess.run(
        [NODE, "--test", str(ROOT / "tests" / "page" / "calc.test.js")], capture_output=True
    )
    assert done.returncode == 0, done.stdout.decode()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def serve():
    """Serve a folder on this computer only."""
    servers = []

    def start(folder) -> str:
        handler = functools.partial(Quiet, directory=str(folder))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}/"

    yield start
    for server in servers:
        server.shutdown()


def show(address: str, width: int = 1000, scheme: str = "light", without: str = "") -> dict:
    assert NODE and BROWSER, "no node or no Chromium"
    version = subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout
    flags = ["--experimental-websocket"] if int(version[1:].split(".")[0]) < 22 else []
    script = str(ROOT / "tests" / "page" / "browser.mjs")
    done = subprocess.run(
        [NODE, *flags, script, BROWSER, address, str(width), scheme, "", without],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_content_security_policy():
    html = (ROOT / "src" / "cidashboard" / "page" / "index.html").read_text()
    assert f'http-equiv="Content-Security-Policy"\n        content="{CSP}"' in html


def built(tmp_path, runs):
    """A site from real stored runs, collected now."""
    store(tmp_path / "data", runs)
    now = datetime.datetime.now(datetime.UTC)
    times = {"bridle": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    (tmp_path / "data" / "collected.json").write_text(json.dumps(times))
    site.build([BRIDLE, AFFIRMATRIX], tmp_path / "data", tmp_path / "site", now, {})
    return tmp_path / "site"


@needs_browser
@pytest.mark.parametrize("width, scheme", [(1000, "light"), (360, "dark")])
def test_page_with_real_runs(tmp_path, serve, width, scheme):
    folder = built(tmp_path, fixture("before-gap", "good", "no-test"))
    address = serve(folder)
    page = show(address, width, scheme)
    assert page["errors"] == []
    assert all(url.startswith((address, "data:")) for url in page["requests"])
    # The first view needs no other data file.
    data = [url for url in page["requests"] if url.endswith(".json")]
    assert data == [f"{address}api/v1/index.json"]
    # "No test ran" is worse than "no data".
    assert page["cards"] == ["bridle", "affirmatrix"]
    assert "There is no complete push yet." in page["text"]
    assert "samples: no test ran. The step “Fetch binary blobs” stopped the job." in page["text"]
    assert "2 built (4 fewer than on 17 Dec)" in page["text"]
    assert "This page was made" not in page["text"]
    # What changed since the last good night.
    assert "Since the last good night, 17 Dec" in page["text"]
    assert "The problem started without a new commit in this repo." in page["text"]
    assert "a dependency that follows a branch" in page["text"]
    # The rest is closed.
    for text in [
        "a report is missing or not complete: samples, upstream.",
        "Run of the first night that was not good",
        "Times of the jobs",
    ]:
        assert text in page["all"] and text not in page["text"], text
    assert "Run of samples" in page["text"]
    assert "GitHub keeps the logs until" in page["text"] or "The logs expired after" in page["text"]
    # One row of 30 days, also on a phone.
    assert page["rows"] == [1] and len(page["boxes"]) == 30
    # Each box stands above its day of the curve.
    assert page["apart"] and max(page["apart"]) < 2
    assert "box s-missing" in page["boxes"] and "box s-no-test-ran" in page["boxes"]
    assert page["canvases"] == 1 and page["overflow"] <= 0
    assert any(f.startswith("SUMMARY") for f in page["focus"])
    assert all(f.endswith("solid") for f in page["focus"] if not f.startswith("BODY"))


def every_state(folder):
    """One project for each state, made from the entry of the built bridle."""
    path = folder / "api" / "v1" / "index.json"
    index = read(path)
    bridle = next(p for p in index["projects"] if p["project"] == "bridle")
    old = "2026-01-01T00:00:00Z"
    night = {"night": 1, "date": "2026-12-17", "state": "passed", "passed_by_depth": {"run": 3}}
    cases = {
        "a-passed": {"state": "passed", "problems": {}},
        "b-failed": {"state": "failed"},
        "c-nofit": {"state": "entry-does-not-fit"},
        "d-noreport": {"state": "no-report", "last_good_night": None, "last_good_date": None},
        "e-running": {"state": "passed", "running": True, "incomplete": True},
        "f-old": {"state": "passed", "collected": old},
        "g-unknown": {"state": "passed", "collected": None},
        "h-none": {
            "state": None,
            "night": None,
            "date": None,
            "started": None,
            "recent": [],
            "missing_dates": [],
            "problems": {},
        },
        "i-stopped": {
            "state": "passed",
            "problems": {},
            "date": "2026-12-17",
            "passed_by_depth": {"configure": 3},
            "recent": [night],
            "missing_dates": ["2026-12-18", "2026-12-19"],
        },
        "j-pushes": {
            "event": "push",
            "state": "passed",
            "problems": {},
            "missing_dates": [],
            "recent": [night | {"state": "failed"}, night | {"night": 2}],
        },
    }
    # All jobs passed, but a test is gone.
    none = {"count": 0, "list": []}
    test = {"job": "hil", "name": HOSTILE, "file": "tests/x.json"}
    cases["m-gone"] = {
        "state": "passed",
        "problems": {},
        "changes": {
            "base": {
                "night": 1,
                "date": "2026-12-16",
                "commit": "aaaaaaa",
                "good": True,
                "run_url": "https://github.com/tiacsys/bridle/actions/runs/1",
                "logs_until": "2030-01-01",
            },
            "first_bad": None,
            "same_commit": None,
            "night_commits": [{"night": 1, "date": "2026-12-16", "commit": "aaaaaaa"}],
            "same_commit_jobs": [],
            "removed_jobs": ["gone-job"],
            "marks": {
                "count": 1,
                "list": [
                    {"metric": "run_s", "job": "hil", "name": HOSTILE, "value": 3, "median": 1}
                    | {"low": 1, "high": 1}
                ],
            },
            "judged": 1,
            "not_judged": 0,
            "compare_url": None,
            "tests": {"new": none, "repaired": none, "newly_failed": none}
            | {"missing": {"count": 1, "list": [test | {"last_date": "2026-12-16"}]}},
            "jobs": {
                "hil": {"state": "passed", "depth": "build", "was_depth": "run", "compared": True}
            },
        },
    }
    step = {"state": "failed", "depth": "run", "failed": 1, "failed_step": HOSTILE}
    cases["b-failed"]["problems"] = {"hil": step, "samples": step | {"state": "no-test-ran"}}
    # The stored night is old: without this, each pass would be one of stopped nights.
    base = bridle | {"missing_dates": []}
    index["projects"] = [base | {"project": name} | more for name, more in cases.items()]
    jsonschema.validate(index, read(folder / "api" / "v1" / "schema" / "index.schema.json"))
    # What the schema does not allow: a newer state, and broken entries.
    good = base | {"project": "k-new", "state": "new-state", "problems": {}}
    broken = [None, {"state": "passed"}, bridle | {"project": "l-broken", "recent": "no list"}]
    index["projects"] += [good, *broken]
    path.write_text(json.dumps(index))


def contrast(first: str, second: str) -> float:
    """Between two colours as `rgb(r, g, b)`."""

    def light(colour):
        parts = [int(n) / 255 for n in re.findall(r"\d+", colour)[:3]]
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return sum(w * c for w, c in zip((0.2126, 0.7152, 0.0722), parts, strict=True))

    low, high = sorted([light(first), light(second)])
    return (high + 0.05) / (low + 0.05)


@needs_browser
def test_page_with_each_state(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    every_state(folder)
    page = show(serve(folder), scheme="dark")
    assert page["errors"] == []
    # Only the fresh projects that passed come last.
    assert page["cards"][-3:] == ["a-passed", "j-pushes", "m-gone"]
    assert "l-broken" not in page["cards"] and len(page["cards"]) == 12
    assert "3 projects cannot be shown: the data is broken." in page["text"]
    shown = dict(zip(page["cards"], page["shown"], strict=True))
    badges = {name: [b["text"] for b in card["badges"]] for name, card in shown.items()}
    assert badges["b-failed"] == ["✕ Failed"]
    assert badges["c-nofit"] == ["? Setup does not fit"]
    assert badges["d-noreport"] == ["– No report"]
    assert badges["h-none"] == ["– No data yet"]
    assert badges["i-stopped"] == ["No night since 17 Dec"]
    assert badges["k-new"] == ["? new-state"]
    new = shown["k-new"]["badges"][0]
    assert contrast(new["color"], new["background"]) >= 4.5
    assert page["cards"].index("i-stopped") < page["cards"].index("f-old")
    old = dict(zip(page["cards"], page["badges"], strict=False))
    assert "old" not in old["a-passed"]
    assert "old" in old["f-old"] and "old" in old["g-unknown"]
    assert f"1 test missing: hil: {HOSTILE}, last on 16 Dec." in page["text"]
    assert "No longer in projects.yaml: gone-job." in page["text"]
    assert f"hil: {HOSTILE}, run time 3 s, usually about 1 s." in page["text"]
    assert "hil: the depth in projects.yaml went from run to build." in page["text"]
    assert "Run of the last good night, 16 Dec" in page["all"]
    assert "Since the good night before" in page["text"]
    # All problems, the worst first.
    assert [text.split(":")[0] for text in shown["b-failed"]["problems"]] == ["hil", "samples"]
    # A day with a failed push and a later one that passed.
    day = [d for d in shown["j-pushes"]["days"] if d["text"].startswith("17 Dec")]
    assert day == [
        {
            "class": "box s-failed later",
            "text": "17 Dec: Failed, the worst of 2 pushes; a later push passed",
        }
    ]
    assert [row[:2] for row in shown["j-pushes"]["rows"]] == [
        ["17 Dec", "Passed"],
        ["17 Dec", "Failed"],
    ]
    links = shown["a-passed"]["links"]
    assert [link["text"].endswith(" of a-passed") for link in links] == [True, True]
    assert links[0]["href"].startswith("https://github.com/") and links[0]["rel"] == "noreferrer"
    for text in ["old result", "It is not known when data was last collected.",
                 "A newer night is still running.", "The newest runs are left out",
                 "There is no night yet in which all jobs passed.",
                 "There is no complete night yet."]:  # fmt: skip
        assert text in page["text"]
    # Untrusted text stays text.
    assert HOSTILE in page["text"] and page["injected"] == 0
    assert not [
        link for link in page["links"] if not link.startswith(("https://github.com/", "api/"))
    ]


@needs_browser
def test_page_without_data(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    address = serve(folder)

    # A browser that cannot run the page shows the text of the HTML file.
    for without in ("nojs", "app.js"):
        page = show(address, without=without)
        assert "your browser cannot show the page" in page["text"], without
    blocked = show(address, without="index.json")
    assert "The data does not load. Try again later." in blocked["text"]

    path = folder / "api" / "v1" / "index.json"
    path.write_text(json.dumps(read(path) | {"projects": [], "generated": "2026-01-01T00:00:00Z"}))
    page = show(address)
    assert page["errors"] == [] and page["cards"] == []
    assert "The data has no project yet." in page["text"]
    assert "This page was made" in page["text"] and "It is old." in page["text"]

    path.unlink()
    page = show(address)
    assert "The data does not load. Try again later. (HTTP 404)" in page["text"]
    # The browser notes the missing file; the page itself has no fault.
    assert all("404" in error for error in page["errors"])
