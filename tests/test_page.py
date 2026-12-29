# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The page: its calculations with node, the page itself in Chromium."""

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
PAGE = ROOT / "tests" / "fixtures" / "page"
NOW = datetime.datetime(2026, 12, 22, 18, tzinfo=datetime.UTC)  # after the newest stored night
HOSTILE = "<img src=x onerror=alert(1)> {{ 7*7 }}"


@needs_node
@pytest.mark.parametrize(
    "file", sorted((ROOT / "tests" / "page").glob("*.test.js")), ids=lambda file: file.name
)
def test_calculations(file):
    assert NODE, "no node"
    done = subprocess.run([NODE, "--test", str(file)], capture_output=True)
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


def show(
    address: str, width: int = 1360, scheme: str = "light", without: str = "", steps=()
) -> dict:
    """What the page shows after the steps, see browser.mjs."""
    assert NODE and BROWSER, "no node or no Chromium"
    version = subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout
    flags = ["--experimental-websocket"] if int(version[1:].split(".")[0]) < 22 else []
    script = str(ROOT / "tests" / "page" / "browser.mjs")
    done = subprocess.run(
        [NODE, *flags, script, BROWSER, address, str(width), scheme, "", without],
        capture_output=True,
        text=True,
        timeout=90,
        env=os.environ | {"STEPS": json.dumps(steps), "NOW": NOW.isoformat()},
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_content_security_policy():
    html = (ROOT / "src" / "cidashboard" / "page" / "index.html").read_text()
    assert f'http-equiv="Content-Security-Policy"\n        content="{CSP}"' in html


def center(selector: str) -> str:
    """For a step: the middle of an element."""
    return (
        f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
        " e.scrollIntoView({ block: 'center' }); const b = e.getBoundingClientRect();"
        " return [b.left + b.width / 2, b.top + b.height / 2]; })()"
    )


def change(path, edit) -> None:
    """Edit a JSON file of the site."""
    content = read(path)
    edit(content)
    path.write_text(json.dumps(content))


def add_times(folder) -> None:
    """Give the built site the times of `index.json`, as the collector stores them for a PR."""
    times = read(PAGE / "times.json")

    def edit(index):
        for entry in index["projects"]:
            entry["times"] = times[entry["project"]]["times"]

    change(folder / "api" / "v1" / "index.json", edit)


def add_prs(folder, edit=lambda content: None) -> None:
    """Give the built bridle the file of the pull requests."""
    content = read(PAGE / "prs.json")
    edit(content)
    root = folder / "api" / "v1"
    (root / "bridle" / "prs.json").write_text(json.dumps(content))

    def link(index):
        next(p for p in index["projects"] if p["project"] == "bridle")["prs"] = "bridle/prs.json"

    change(root / "index.json", link)


def built(tmp_path, runs):
    """A site from real stored runs, collected at NOW."""
    store(tmp_path / "data", runs)
    times = {"bridle": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}
    (tmp_path / "data" / "collected.json").write_text(json.dumps(times))
    site.build([BRIDLE, AFFIRMATRIX], tmp_path / "data", tmp_path / "site", NOW, {})
    return tmp_path / "site"


@needs_browser
@pytest.mark.parametrize("width, scheme", [(1360, "light"), (360, "dark")])
def test_overview_with_real_runs(tmp_path, serve, width, scheme):
    folder = built(tmp_path, fixture("before-gap", "good", "no-test"))
    add_times(folder)
    address = serve(folder)
    page = show(address, width, scheme)
    assert page["errors"] == [] and page["title"] == "CI dashboard"
    assert all(url.startswith((address, "data:")) for url in page["requests"])
    # The overview needs no other data file.
    data = [url for url in page["requests"] if url.endswith(".json")]
    assert data == [f"{address}api/v1/index.json"]
    # "No test ran" is worse than "no data". The menu has the same order.
    assert [p["name"] for p in page["projects"]] == ["bridle", "affirmatrix"]
    assert page["menu"] == [
        {"text": "Overview", "href": "./", "current": "page"},
        {"text": "∅bridle: No test ran", "href": "./?project=bridle", "current": None},
        {"text": "–affirmatrix: No data yet, with a note about its data"}
        | {"href": "./?project=affirmatrix", "current": None},
    ]
    bridle, affirmatrix = page["projects"]
    assert bridle["cells"][1] == "∅ No test ranlast good: 17 Dec"
    assert bridle["cells"][3:] == [
        "▲ longer than usual: 2 h 49 minusually 32 min",
        "▲ longer than usual: 2 h 11 minusually 3 s",
        "10 h 43 minusually 11 h 41 minshorter: samples and upstream stopped early",
    ]
    assert "It is not known when data was last collected." in affirmatrix["cells"][1]
    # One row of 30 days, also on a phone.
    assert page["rows"] == [1] and len(bridle["days"]) == 30
    shown = [day["class"] for day in bridle["days"]]
    assert "box s-missing" in shown and "box s-no-test-ran" in shown
    assert page["overflow"] <= 0 and "This page was made" not in page["text"]


@needs_browser
@pytest.mark.parametrize("width, scheme", [(1360, "light"), (360, "dark")])
def test_project_with_real_runs(tmp_path, serve, width, scheme):
    folder = built(tmp_path, fixture("before-gap", "good", "no-test"))
    add_times(folder)
    address = serve(folder)
    page = show(f"{address}?project=bridle", width, scheme)
    assert page["errors"] == [] and page["title"] == "bridle – CI dashboard"
    assert [m["current"] for m in page["menu"]] == [None, "page", None]
    assert page["badges"][0]["text"] == "No test ran" and "Newest night: 22 Dec" in page["text"]
    assert page["alerts"] == [
        "samples: no test ran, stopped in “Fetch binary blobs” · "
        "upstream: no test ran, stopped in “Fetch binary blobs” · 4 tests missing "
        "Details of the problem"
    ]
    assert [tile[0] for tile in page["tiles"]] == [
        "Time per PR, last 10",
        "of that, waiting for a runner",
        "Duration of the last night, from the planned start",
        "Tests that passed",
    ]
    assert page["tiles"][3][1].startswith("▼ fewer than in the last good night: ")
    assert page["overflow"] <= 0

    page = show(f"{address}?project=bridle&view=details", width, scheme)
    assert page["errors"] == [] and page["title"] == "Details – bridle – CI dashboard"
    for text in [
        "samples: no test ran. The step “Fetch binary blobs” stopped the job.",
        "Since the last good night, 17 Dec",
        "The problem started without a new commit in this repo.",
        "a report is missing or not complete: samples, upstream.",
        "Run of the first night that was not good",
        "Times of the jobs",
        "Run of samples",
    ]:
        assert text in page["text"], text
    assert "differs from their middle value by at least 10 %" in page["all"]
    assert page["overflow"] <= 0


@needs_browser
def test_without_the_times(tmp_path, serve):
    """Older data files: a number without data is not there."""
    folder = built(tmp_path, fixture("good"))
    change(
        folder / "api" / "v1" / "index.json",
        lambda index: [entry.pop("times", None) for entry in index["projects"]],
    )
    address = serve(folder)
    page = show(f"{address}?project=bridle")
    assert page["errors"] == [] and [tile[0] for tile in page["tiles"]] == ["Tests that passed"]
    assert show(address)["projects"][0]["cells"][3:] == ["–", "–", "–"]


@needs_browser
def test_keyboard_links_and_the_back_button(tmp_path, serve):
    address = serve(built(tmp_path, fixture("good")))
    here = """[location.search, document.querySelector('h1').textContent,
      document.activeElement.tagName]"""
    page = show(
        address,
        steps=[
            {"key": "Tab"},
            {"key": "Tab"},
            "document.activeElement.textContent",
            {"key": "Enter"},
            here,
            {"click": center(".tabs a:last-child")},
            here,
            "history.back()",
            here,
        ],
    )
    first, _, opened, _, details, _, back = page["steps"][2:]
    assert first.startswith("–affirmatrix")
    assert opened == ["?project=affirmatrix", "affirmatrix", "H1"]
    assert details == ["?project=affirmatrix&view=details", "affirmatrix", "H1"]
    assert back[:2] == ["?project=affirmatrix", "affirmatrix"]
    # The page did not load again, and the focus can be seen.
    assert len([url for url in page["requests"] if url.endswith("index.json")]) == 1
    assert all(f.endswith("solid") for f in page["focus"] if not f.startswith("BODY"))


@needs_browser
def test_unknown_project(tmp_path, serve):
    address = serve(built(tmp_path, fixture("good")))
    for query in ("?project=nothing", "?project=../bridle", "?project="):
        page = show(address + query)
        assert page["alerts"] == ["There is no project with this name."], query
        assert len(page["menu"]) == 3 and page["errors"] == []
    page = show(address + "?project=bridle&view=foo")
    assert "There is no view “foo”. This shows the summary." in page["alerts"]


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
    address = serve(folder)
    page = show(address, scheme="dark")
    assert page["errors"] == []
    names = [p["name"] for p in page["projects"]]
    # Only the fresh projects that passed come last.
    assert names[-3:] == ["a-passed", "j-pushes", "m-gone"]
    assert "l-broken" not in names and len(names) == 12
    assert len(page["menu"]) == 13
    assert "3 projects cannot be shown: the data is broken." in page["alerts"]
    state = {p["name"]: p["cells"][1] for p in page["projects"]}
    assert state["b-failed"].startswith("✕ Failed")
    assert state["c-nofit"].startswith("? Setup does not fit")
    assert state["d-noreport"] == "– No reportno good night yet"
    assert state["h-none"] == "– No data yet"
    assert "No night since 17 Dec." in state["i-stopped"]
    assert state["k-new"].startswith("? new-state")
    assert names.index("i-stopped") < names.index("f-old")
    assert "(old result)" not in state["a-passed"]
    assert "(old result)" in state["f-old"] and "(old result)" in state["g-unknown"]
    assert "It is not known when data was last collected." in state["g-unknown"]
    assert "The newest runs are left out" in state["e-running"]
    # A day with a failed push and a later one that passed.
    pushes = next(p for p in page["projects"] if p["name"] == "j-pushes")
    assert [d for d in pushes["days"] if d["text"].startswith("17 Dec")] == [
        {
            "class": "box s-failed later",
            "text": "17 Dec: Failed, the worst of 2 pushes; a later push passed",
        }
    ]

    def project(name, view="details"):
        page = show(f"{address}?project={name}&view={view}")
        # These projects have no other files.
        assert all("404" in error for error in page["errors"]), name
        return page

    stopped = project("i-stopped")["badges"][0]
    assert stopped["text"] == "No night since 17 Dec"
    for name in ("k-new", "d-noreport", "c-nofit", "f-old", "b-failed"):
        shown = project(name)["badges"][0]
        back = "rgb(243, 244, 246)" if shown["background"] == "rgba(0, 0, 0, 0)" else None
        assert contrast(shown["color"], back or shown["background"]) >= 4.5, name
    assert "A newer night is still running." in project("e-running", "summary")["text"]
    assert "There is no complete night yet." in project("h-none", "summary")["text"]
    broken = project("l-broken")
    assert broken["alerts"] == ["This project cannot be shown: the data is broken."]
    gone = project("m-gone")
    assert "1 test missing Details" not in gone["text"] and "1 test missing" in gone["alerts"][0]
    assert f"1 test missing: hil: {HOSTILE}, last on 16 Dec." in gone["text"]
    assert "No longer in projects.yaml: gone-job." in gone["text"]
    assert "hil: the depth in projects.yaml went from run to build." in gone["text"]
    assert "Run of the last good night, 16 Dec" in gone["text"]
    assert "Since the good night before" in gone["text"]
    # Untrusted text stays text, and links go only to GitHub and to our own files.
    failed = project("b-failed")
    assert HOSTILE in failed["alerts"][0] and HOSTILE in failed["text"]
    assert set(gone["rels"]) == {"noreferrer"}
    for shown in (gone, failed):
        assert shown["injected"] == 0 and set(shown["rels"]) <= {"noreferrer"}
        assert all(
            link.startswith(("https://github.com/", "./", "api/")) for link in shown["links"]
        )


@needs_browser
def test_broken_changes_hide_only_their_part(tmp_path, serve):
    folder = built(tmp_path, fixture("good", "no-test"))

    change(
        folder / "api" / "v1" / "bridle" / "latest.json",
        lambda latest: latest["changes"].update(night_commits=None),
    )
    page = show(f"{serve(folder)}?project=bridle&view=details")
    assert page["errors"] == [] and "Run of samples" in page["text"]
    assert page["alerts"][-1:] == ["This part cannot be shown: the data is broken."]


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
    assert page["errors"] == [] and page["projects"] == []
    assert "The data has no project yet." in page["text"]
    assert "This page was made" in page["text"] and "It is old." in page["text"]

    path.unlink()
    page = show(address)
    assert "The data does not load. Try again later. (HTTP 404)" in page["text"]
    # The browser notes the missing file; the page itself has no fault.
    assert all("404" in error for error in page["errors"])


def chart(number: int) -> str:
    return f"Chart.getChart(document.querySelectorAll('canvas')[{number}])"


def element(number: int, of: str) -> str:
    """For a step: where a bar or dot of a chart is, after scrolling to it."""
    return (
        f"(() => {{ const c = {chart(number)}; c.canvas.scrollIntoView({{ block: 'center' }});"
        f" const at = c.canvas.getBoundingClientRect(), e = c.getDatasetMeta({of};"
        " const p = e.getCenterPoint(); return [at.left + p.x, at.top + p.y]; })()"
    )


def popup(number: int) -> str:
    tooltip = f"{chart(number)}.tooltip"
    return f"[...{tooltip}.title, ...{tooltip}.body.flatMap((b) => b.lines), ...{tooltip}.footer]"


HERE = "location.search + location.hash"


@needs_browser
def test_charts_of_the_pull_requests(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))

    def hostile(content):
        content["prs"][0]["title"] = HOSTILE

    add_prs(folder, hostile)
    address = serve(folder)
    steps = [
        # The dots stand in front of the bars. The first PR is the first dot.
        {"move": element(0, "0).data[0]")},
        popup(0),
        {"move": element(1, "0).data[3]")},
        popup(1),
        {"click": center(".keys button")},
        f"[{chart(1)}.isDatasetVisible(0), {chart(1)}.isDatasetVisible(1)]",
        # The axis fits what is still visible: the longest run, not the longest wait.
        f"[{chart(1)}.scales.x.options.title.text, {chart(1)}.scales.x.max]",
        "document.querySelector('.keys button').ariaPressed",
        {"click": center(".keys button")},
        f"{chart(1)}.isDatasetVisible(0)",
        {"click": element(0, "0).data[4]")},  # a dot opens its own PR
        HERE,
        "history.back()",
        "new Promise((done) => setTimeout(done, 300))",
        f"[0, 1].map((i) => i ? {chart(1)}.scales.x.options.title.text"
        f" : ['x', 'y'].map((k) => {chart(0)}.scales[k].options.title.text))",
        {"click": element(1, "0).data[3]")},
        HERE,
        "document.activeElement.id",
    ]
    page = show(f"{address}?project=bridle", steps=steps)
    assert page["errors"] == []
    dot, parts, hidden, fitted, pressed, again, picked, _, _, axes, opened, focus = [
        value for step, value in zip(steps, page["steps"], strict=True) if isinstance(step, str)
    ]
    assert dot[-2:] == [f"#684 {HOSTILE}", "35 min"]
    assert parts[0].startswith("#627 ") and " waiting: 6 h 27 min" in parts
    assert " running: 35 min" in parts
    assert parts[-1] == "Total: 7 h 2 min. Last: QA Acceptance Test"
    assert fitted == ["minutes", 60]
    assert picked == "?project=bridle&view=details&pr=617#pr"
    assert hidden == [False, True] and pressed == "false" and again is True
    assert axes == [["hours", "number of PRs"], "hours"]
    assert opened == "?project=bridle&view=details&pr=627#pr" and focus == "pr"
    assert "7 h 2 min until all checks were done" in page["text"]
    assert "Run integration tests for shields" in page["all"] and page["injected"] == 0


@needs_browser
def test_pull_requests_with_the_keyboard_and_the_table(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    add_prs(folder)
    steps = [
        "document.querySelector('.numbers summary').focus()",
        {"key": "Enter"},
        {"key": "Tab"},
        {"key": "Tab"},
        "document.activeElement.textContent",
        "document.querySelectorAll('.numbers tbody tr').length",
        {"key": "Enter"},
        HERE,
        "(() => { const s = document.querySelector('select'); s.value = '631';"
        " s.dispatchEvent(new Event('change')); })()",
        HERE,
        "document.querySelector('.panel h3').textContent",
    ]
    page = show(f"{serve(folder)}?project=bridle", 360, steps=steps)
    first, rows, opened, chosen, title = [page["steps"][i] for i in (4, 5, 7, 9, 10)]
    assert first.startswith("#684 ") and rows == 24
    assert opened == "?project=bridle&view=details&pr=684#pr"
    assert chosen == "?project=bridle&view=details&pr=631#pr"
    assert title == "46 min until all checks were done"
    assert page["errors"] == [] and page["overflow"] <= 0


@needs_browser
def test_pull_requests_that_do_not_fit(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    add_prs(folder, lambda content: content["prs"].extend([None, {"pr": 1}]))
    address = serve(folder)
    # An unknown PR: say it, and never show another one.
    for query in ("pr=9999", "pr=x", "pr="):
        page = show(f"{address}?project=bridle&view=details&{query}")
        wanted = query.removeprefix("pr=")
        said = f"There is no data for the pull request “{wanted}” of this address."
        assert said in page["alerts"], query
        assert "until all checks were done" not in page["all"]
        assert "Choose a pull request" in page["all"] and page["errors"] == []
    assert "2 pull requests cannot be shown: the data is broken." in page["alerts"]

    path = folder / "api" / "v1" / "bridle" / "prs.json"
    path.write_text(json.dumps({"format": 1, "prs": [None]}))
    page = show(f"{address}?project=bridle")
    assert "1 pull request cannot be shown: the data is broken." in page["alerts"]
    assert "There is no pull request" not in page["text"]
    path.write_text(json.dumps({"format": 1, "prs": []}))
    assert "There is no pull request in the data yet." in show(f"{address}?project=bridle")["text"]
    wrong = [("null", "unknown format"), ('{"format": 1}', "unknown format"), ("{", "JSON")]
    for content, reason in [*wrong, (None, "HTTP 404")]:
        path.write_text(content) if content else path.unlink()
        page = show(f"{address}?project=bridle")
        assert any("The pull requests do not load." in a and reason in a for a in page["alerts"])
        # The rest of the summary stays.
        assert page["tiles"] and "Time until all checks are done" not in page["text"]


@needs_browser
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_legend_and_headings_on_a_phone(tmp_path, serve, scheme):
    folder = built(tmp_path, fixture("good"))

    def edit(content):
        content["prs"][3]["jobs"][0] |= {"attempt": 2}
        del content["prs"][3]["jobs"][1]["workflow"]

    add_prs(folder, edit)
    address = serve(folder)
    style = "getComputedStyle(document.querySelector('{}')).{}"
    heading = "[document.querySelector('#pr').getBoundingClientRect().top,"
    heading += " document.querySelector('nav').getBoundingClientRect().bottom, innerHeight]"
    steps = [
        f"[{style.format('.keys .c-wait', 'backgroundColor')},"
        f" {style.format('.panel', 'backgroundColor')}]",
        {"click": center(".keys button")},
        f"[{style.format('.keys button', 'color')}, {style.format('.keys button', 'opacity')},"
        " document.querySelector('.keys button').getBoundingClientRect().height]",
        {"click": center(".keys button")},
        {"click": element(1, "1).data[3]")},
        heading,
        "[...document.querySelectorAll('.scroll tbody tr')].map((r) => r.innerText)",
    ]
    page = show(f"{address}?project=bridle", 390, scheme, steps=steps)
    assert page["errors"] == [] and page["overflow"] <= 0
    wait, card = page["steps"][0]
    colour, opacity, height = page["steps"][2]
    assert contrast(wait, card) >= 3 and contrast(colour, card) >= 4.5
    assert opacity == "1" and height >= 24
    # The heading is below the bar, also if the address asks for it.
    direct = show(f"{address}?project=bridle&pr=627#pr", 390, scheme, steps=[heading])
    for top, bar, screen in (page["steps"][5], direct["steps"][0]):
        assert bar <= top < screen / 2
    assert "7 h 2 min until all checks were done" in direct["text"]
    assert "undefined" not in page["all"] and "unknown" in page["all"]
    assert "success, attempt 2" in page["all"]


@needs_browser
def test_few_pull_requests(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    add_prs(folder, lambda content: content.update(prs=content["prs"][:3]))
    page = show(f"{serve(folder)}?project=bridle")
    assert "Fewer than 5 earlier PRs: no comparison. Dots: the last 3, " in page["text"]
    assert "Where the time went, last 3 PRs" in page["text"]


def click_night(number: int, label: str) -> dict:
    """A click in a chart of the nights, at the night with this label."""
    return {
        "click": f"(() => {{ const c = {chart(number)};"
        " c.canvas.scrollIntoView({ block: 'center' });"
        " const at = c.canvas.getBoundingClientRect();"
        f" const x = c.scales.x.getPixelForValue(c.data.labels.indexOf({json.dumps(label)}));"
        " return [at.left + x, at.top + c.chartArea.top + 5]; })()"
    }


def stored_jobs(folder) -> dict[str, dict]:
    """The nights of the site by date."""
    rows = read(folder / "api" / "v1" / "bridle" / "nights.json")["nights"]
    return {row["date"]: row for row in rows}


@needs_browser
def test_charts_of_the_nights(tmp_path, serve):
    runs = fixture("before-gap", "after-gap", "good", "no-test")
    folder = built(tmp_path, runs)
    address = serve(folder)
    data = f"(() => {{ const c = {chart(1)}; return [c.data.labels, c.data.datasets.map("
    data += "(d) => [d.label, d.data, d.pointStyle]), c.scales.y.options.title.text]; })()"
    last = f"{chart(1)}.data.labels.length - 1"
    steps = [
        "[...document.querySelectorAll('.plot canvas')].map((c) => c.ariaLabel.split('.')[0])",
        data,
        {"move": element(1, f"0).data[{last}]")},
        popup(1),
        {"click": center(".grid .panel:nth-child(2) .keys button")},
        f"{chart(1)}.isDatasetVisible(0)",
        {"move": element(3, f"0).data[{last}]")},
        popup(3),
        {"click": center("input[value=all] + span")},
        [HERE, f"{chart(1)}.data.labels", f"{chart(1)}.isDatasetVisible(0)"],
        # The curve has a gap at a missing night.
        f"(() => {{ const c = {chart(1)}, i = c.data.datasets.findIndex((d) => d.label === 'hil');"
        " return [c.data.datasets[i].data[c.data.labels.indexOf('20 Dec 2026')],"
        " c.getDatasetMeta(i).dataset.segments.length]; })()",
        click_night(1, "20 Dec 2026"),  # no night: nothing opens
        HERE,
        click_night(1, "17 Dec 2026"),
        HERE,
        "document.activeElement.id",
    ]
    steps[9] = f"[{', '.join(steps[9])}]"
    page = show(f"{address}?project=bridle", steps=steps)
    assert page["errors"] == []
    done = page["steps"]
    assert done[0] == [
        "Tests that passed",
        "Run time of each job",
        "Start delay",
        "Longest wait for a runner",
    ]
    labels, sets, unit = done[1]
    assert labels[-1] == "22 Dec" and "20 Dec" in labels and unit in ("hours", "minutes")
    # Each value of the curves is the time of the stored run.
    size = {"hours": 3600, "minutes": 60}[unit]
    stored = {(run["run"], job["job"]): job for run in runs for job in run["jobs"]}
    rows, compared = stored_jobs(folder), 0
    for name, values, signs in sets:
        for label, value, sign in zip(labels, values, signs, strict=True):
            job = rows.get(f"2026-12-{int(label.split()[0]):02}", {"jobs": {}})["jobs"].get(name)
            if "Dec" not in label or not job or "ci_s" not in job:
                assert value is None or "Nov" in label
                continue
            assert round(value * size) == stored[job["run"], name]["ci_s"]
            assert (sign == "crossRot") is (job["state"] == "no-test-ran")
            compared += 1
    assert compared >= 8
    assert done[3][0] == "22 Dec: No test ran" and " samples: 8 min, stopped early" in done[3]
    assert done[5] is False
    assert done[7][0] == "22 Dec: No test ran" and len(done[7]) == 6
    # A curve that is off stays off in another range.
    query, years, visible = done[9]
    assert query == "?project=bridle&range=all" and visible is False
    assert years[0].endswith(" 2026") and years[-1] == "22 Dec 2026"
    assert done[10][0] is None and done[10][1] > 1
    assert done[12] == query
    assert done[14] == "?project=bridle&view=details&night=49995986839&range=all#night"
    assert done[15] == "night" and "Night of 17 Dec: Passed" in page["text"]


@needs_browser
def test_nights_with_the_keyboard_and_the_table(tmp_path, serve):
    folder = built(tmp_path, fixture("after-gap", "good", "no-test"))
    cells = "[...document.querySelectorAll('.numbers tbody tr')].map("
    cells += "(r) => [...r.children].map((c) => c.textContent))"
    steps = [
        "document.querySelector('input[value=\"30\"]').focus()",
        {"key": "Tab"},
        "document.activeElement.classList.contains('scroll')",
        "document.querySelector('.numbers summary').focus()",
        {"key": "Enter"},
        cells,
        {"key": "Tab"},
        {"key": "Tab"},
        {"key": "Enter"},
        HERE,
    ]
    page = show(f"{serve(folder)}?project=bridle", 360, "dark", steps=steps)
    rows = page["steps"][5]
    assert rows[0][:2] == ["22 Dec", "No test ran"] and rows[0][8] == "samples, upstream"
    assert rows[2][:2] == ["20 Dec", "No night"]
    assert page["steps"][9] == "?project=bridle&view=details&night=50999048427#night"
    assert page["errors"] == [] and page["overflow"] <= 0


@needs_browser
def test_nights_that_do_not_fit(tmp_path, serve):
    folder = built(tmp_path, fixture("before-gap", "good", "no-test"))
    address = serve(folder)
    root = folder / "api" / "v1" / "bridle"
    details = f"{address}?project=bridle&view=details"

    # A date opens its night. An older night opens also if the charts show 30 days.
    assert "Night of 17 Dec: Passed" in show(f"{details}&night=2026-12-17")["text"]
    old = read(root / "nights.json")["nights"][0]
    short = read(root / "nights-30.json")
    short["nights"] = short["nights"][1:]
    (root / "nights-30.json").write_text(json.dumps(short))
    page = show(f"{details}&night={old['night']}")
    assert old["date"] < "2026-11-22" and "Night of 30 Oct" in page["text"]
    # What does not exist gives a message, and no other night.
    for night, said in [
        ("2026-12-20", "There is no night on 2026-12-20."),
        ("5", "There is no night “5” in the data."),
        ("x", "There is no night “x” in the data."),
    ]:
        page = show(f"{details}&night={night}")
        assert said in page["alerts"] and "Night of" not in page["all"], night
        assert "Choose a night" in page["all"] and page["errors"] == []
    page = show(f"{address}?project=bridle&range=7")
    assert "There is no time range “7”. This shows 30 days." in page["alerts"]

    # A file that does not load, and nights that are broken.
    (root / "nights.json").unlink()
    page = show(f"{address}?project=bridle&range=365")
    assert any("Not all nights load." in a and "only the last" in a for a in page["alerts"])
    assert page["canvases"] == 4
    page = show(f"{details}&night=5")
    assert "Night of" not in page["all"]
    short["nights"] += [None, {"date": "2026-12-30"}]
    short["nights"][-3]["jobs"]["hil"]["marks"] = None
    (root / "nights-30.json").write_text(json.dumps(short))
    page = show(f"{address}?project=bridle")
    assert "2 nights cannot be shown: the data is broken." in page["alerts"]
    assert page["canvases"] == 4 and page["errors"] == []
    # Only broken nights: it is not known that there is none.
    short["nights"] = [None]
    (root / "nights-30.json").write_text(json.dumps(short))
    for view in ("summary", "details"):
        page = show(f"{address}?project=bridle&view={view}")
        assert "1 night cannot be shown: the data is broken." in page["alerts"]
        assert "There is no night" not in page["text"] and page["errors"] == []
    (root / "nights-30.json").write_text('{"format": 1}')
    page = show(f"{address}?project=bridle")
    assert any("(unknown format)" in a or "(HTTP 404)" in a for a in page["alerts"])
    assert "There is no night" not in page["text"]
    (root / "nights-30.json").write_text("null")
    page = show(f"{address}?project=bridle")
    assert page["tiles"] and any("Not all nights load." in a for a in page["alerts"])


@needs_browser
def test_the_axis_fits_the_visible_curves(tmp_path, serve):
    folder = built(tmp_path, fixture("before-gap", "after-gap", "good", "no-test"))

    def flat(content):
        for n, row in enumerate(content["nights"]):
            row["jobs"] = {
                "hil": {"state": "passed", "depth": "run", "passed": 32 + n % 2, "ci_s": 8000 + n},
                "samples": {"state": "passed", "depth": "build", "passed": 769, "ci_s": 100},
            }

    change(folder / "api" / "v1" / "bridle" / "nights-30.json", flat)
    axis = "(() => {{ const c = {}; return [c.scales.y.min, c.scales.y.max,"
    axis += " c.canvas.closest('.panel').querySelector('p')?.textContent ?? '']; }})()"
    built_off = {"click": center(".grid .panel:nth-child(1) li:nth-child(2) button")}
    samples = "[...document.querySelectorAll('.grid .panel:nth-child(2) button')]"
    samples += ".find((b) => b.textContent === 'samples').click()"
    steps = [axis.format(chart(0)), built_off, axis.format(chart(0)), built_off]
    steps += [axis.format(chart(0)), samples, axis.format(chart(1))]
    page = show(f"{serve(folder)}?project=bridle", steps=steps)
    assert page["errors"] == []
    before, _, fitted, _, again, _, time = page["steps"]
    assert before == again == [0, 800, ""]
    assert fitted == [31, 34, "The scale starts at 31, not at 0"]
    assert 2 < time[0] < 8000 / 3600 < time[1] < 2.4 and "The scale starts at 2 h " in time[2]


@needs_browser
def test_a_day_with_several_nights(tmp_path, serve):
    folder = built(tmp_path, fixture("good", "no-test"))

    def twice(content):
        first = next(n for n in content["nights"] if n["date"] == "2026-12-17")
        first["started"] = "2026-12-17T08:34:46Z"
        at = content["nights"].index(first)
        content["nights"].insert(at + 1, first | {"night": 7, "started": "2026-12-17T19:05:00Z"})

    for name in ("nights.json", "nights-30.json"):
        change(folder / "api" / "v1" / "bridle" / name, twice)
    address = f"{serve(folder)}?project=bridle&night="
    options = ["[...document.querySelectorAll('#night ~ .pick option')].map((o) => o.textContent)"]
    page = show(address + "2026-12-17", steps=options)
    said = (
        "There are 2 nights on 17 Dec. This is the newest, 19:05 UTC. The others are in the list."
    )
    assert said in page["text"] and "Night of 17 Dec, 19:05 UTC: Passed" in page["text"]
    assert "17 Dec 2026, 08:34 UTC: Passed" in page["steps"][0]
    assert "17 Dec 2026, 19:05 UTC: Passed" in page["steps"][0]
    assert "22 Dec 2026: No test ran" in page["steps"][0]
    # The number of a night is clear.
    assert "There are 2 nights" not in show(address + "7")["text"]


@needs_browser
def test_a_range_without_data(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))

    def later(content):
        content["generated"] = "2027-03-01T00:00:00Z"
        content["missing_dates"] = []

    for name in ("nights.json", "nights-30.json"):
        change(folder / "api" / "v1" / "bridle" / name, later)
    address = serve(folder)
    page = show(f"{address}?project=bridle")
    assert "There is no night in this time range." in page["text"] and page["canvases"] == 0
    assert show(f"{address}?project=bridle&range=90")["canvases"] == 4


@needs_browser
def test_three_years_open_fast(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    path = folder / "api" / "v1" / "bridle" / "nights.json"
    first = datetime.date(2023, 12, 24)

    def many(content):
        row = content["nights"][-1]
        content["missing_dates"] = []
        content["nights"] = [
            row | {"night": n + 1, "date": str(first + datetime.timedelta(days=n))}
            for n in range(1095)
        ]

    change(path, many)
    # When the last chart was drawn, in ms since the page was asked for.
    steps = ["Number(document.documentElement.dataset.drawn)", f"{chart(1)}.data.labels.length"]
    page = show(f"{serve(folder)}?project=bridle&range=all", steps=steps)
    drawn, count = page["steps"]
    assert page["errors"] == [] and count == 1095 and 0 < drawn < 2000


def failing(tmp_path):
    """Nights of bridle with a failed test that has a hostile name, and an expired log."""
    runs = fixture("before-gap", "after-gap", "good", "no-test")
    hil = next(
        run
        for run in runs
        if run["workflow"] == "qa-integration-hil.yml" and run["created"].startswith("2026-12-22")
    )
    hil["jobs"][0]["tests"][0] |= {"name": HOSTILE, "state": "failed", "reason": "Timeout"}
    hil |= {"logs_until": "2020-01-01"}
    return built(tmp_path, runs)


@needs_browser
def test_where_the_time_of_a_pull_request_went(tmp_path, serve):
    folder = built(tmp_path, fixture("good"))
    add_prs(folder)
    steps = [
        "[...document.querySelectorAll('.plot canvas')].slice(0, 3).map((c) => c.ariaLabel)",
        {"move": element(0, "1).data[1]")},
        popup(0),
        # Each workflow has the same colour in all charts.
        f"[{chart(0)}.data.datasets[1].backgroundColor, {chart(1)}.data.datasets.map("
        f"(d) => [d.label, d.backgroundColor]), {chart(0)}.data.labels]",
        f"{chart(0)}.data.datasets.map((d) => d.data[0].map((x) => Math.round(x * 3600)))",
        {"move": element(1, "0).data[2]")},
        popup(1),
        {"click": element(1, "0).data[2]")},
        HERE,
        # Without the longest one, the axis fits the others.
        f"{chart(1)}.scales.x.max",
        {"click": center(".grid .panel:nth-child(1) .keys button")},
        f"{chart(1)}.scales.x.max",
    ]
    page = show(f"{serve(folder)}?project=bridle&view=details&pr=623#pr", steps=steps)
    assert page["errors"] == []
    titles, _, line, colours, spans, _, sums, _, opened, full, _, fitted = page["steps"]
    assert spans == [[0, 21685], [21685, 23223]]  # it waits, and then it runs
    assert titles[0].startswith("6 h 27 min until all checks were done.")
    assert [title.split(".")[0] for title in titles[1:]] == [
        "Run time, by workflow",
        "Waiting time, by workflow",
    ]
    assert line == ["Documentation Build: Build and upload documentation to artifacts"] + [
        "waiting: 58 min",
        "running: 29 min",
        "success",
    ]
    bars, legend, labels = colours
    assert labels[0] == "QA Acceptance Test" and dict(legend) == dict(
        zip(labels, bars, strict=True)
    )
    assert sums[0].startswith("#631 ") and sums[-1] == "Total: 1 h 11 min"
    assert opened == "?project=bridle&view=details&pr=631#pr"
    assert full == 80 and 34 <= fitted <= 40  # 34 min without the acceptance test


@needs_browser
def test_details_of_a_night(tmp_path, serve):
    folder = failing(tmp_path)
    address = serve(folder)
    steps = [
        "document.querySelector('#night').parentElement.innerText",
        f"{chart(0)}.data.labels",
        {"move": element(0, "1).data[0]")},
        popup(0),
        click_night(1, "17 Dec"),
        HERE,
        "document.querySelector('#night').parentElement.innerText",
    ]
    page = show(f"{address}?project=bridle&view=details", steps=steps)
    assert page["errors"] == [] and page["injected"] == 0
    newest, labels, _, line, _, opened, older = page["steps"]
    assert "Where the time went: " in newest and "The last job to end: hil." in newest
    assert labels[0] == "acceptance" and len(labels) == 5
    assert line[0] == "acceptance" and line[-1] == "Passed"
    # The failed test with its reason, and an expired log.
    assert f"{HOSTILE} (" in newest and "failed, Timeout" in newest
    assert "The logs expired after 1 Jan." in newest
    assert "Since the last good night, 17 Dec" in newest and "Times of the jobs" in newest
    # The changes belong to the newest night only.
    assert opened == "?project=bridle&view=details&night=49995986839#night"
    assert "Night of 17 Dec: Passed" in older and "Times of the jobs" not in older
    assert "is known for the newest night." in older


@needs_browser
def test_failed_tests_of_an_older_night(tmp_path, serve):
    folder = failing(tmp_path)
    root = folder / "api" / "v1"

    def newer(index):
        index["projects"][0]["night"] = 1  # so that the night of 22 Dec is an older one

    change(root / "index.json", newer)
    change(root / "bridle" / "latest.json", lambda latest: latest.update(night=1))
    address = f"{serve(folder)}?project=bridle&view=details&night=2026-12-22"
    page = show(address)
    assert "hil: failed, 1 failed test." in page["text"] and HOSTILE in page["text"]
    assert "samples: no test ran." in page["text"] and page["errors"] == []
    # One file that does not load hides only its own part.
    night = stored_jobs(folder)["2026-12-22"]
    hil = night["jobs"]["hil"]
    (root / "bridle" / "runs" / f"{hil['run']}-{hil['attempt']}.json").unlink()
    page = show(address)
    assert any(a.startswith("The run of hil does not load.") for a in page["alerts"])
    assert "samples: no test ran." in page["text"] and "Night of 22 Dec: Failed" in page["text"]
    (root / "bridle" / "latest.json").write_text("null")
    page = show(address)
    assert any(a.startswith("The newest results do not load.") for a in page["alerts"])
    assert "Night of 22 Dec: Failed" in page["text"] and page["canvases"] >= 3


@needs_browser
def test_search_and_history_of_a_test(tmp_path, serve):
    folder = failing(tmp_path)
    root = folder / "api" / "v1" / "bridle"
    tests = read(root / "tests.json")["tests"]
    known = next(t for t in tests if t["depth"] == "run" and t["name"] != HOSTILE)

    def sizes(content):
        first = content["nights"][0]
        content["nights"] = [first | {"flash_b": 80000 + 400 * n} for n in range(3)]

    change(root / known["file"], sizes)
    steps = [
        "document.querySelector('.all-tests').click()",
        "(() => { const box = document.querySelector('input[type=search]');"
        f" box.value = {json.dumps(known['name'].upper())};"
        " box.dispatchEvent(new Event('input')); })()",
        "[...document.querySelectorAll('.tests')].at(-1).innerText",
        "[...document.querySelectorAll('.tests')].at(-1).querySelector('button').click()",
        "document.activeElement.id",
        "document.querySelector('#history').parentElement.innerText",
    ]
    page = show(f"{serve(folder)}?project=bridle&view=details", 360, "dark", steps=steps)
    listed, _, focus, history = page["steps"][2:]
    assert known["name"] in listed and focus == "history"
    assert f"History of {known['name']}" in history
    assert "The scale starts at 80,000 bytes, not at 0" in history and "80,800 bytes" in history
    assert page["errors"] == [] and page["overflow"] <= 0


@needs_browser
def test_details_of_older_data_files(tmp_path, serve):
    """Without starts, durations and attempts: the parts without data are not there."""
    folder = failing(tmp_path)
    root = folder / "api" / "v1"

    def strip(content):
        for night in content["nights"]:
            for name in ("duration_s", "stopped_early"):
                night.pop(name, None)
            for job in night["jobs"].values():
                for name in ("start_s", "attempt"):
                    job.pop(name, None)

    for name in ("nights.json", "nights-30.json"):
        change(root / "bridle" / name, strip)
    change(root / "index.json", lambda index: index["projects"][0].pop("times", None))
    address = serve(folder)
    page = show(f"{address}?project=bridle&view=details")
    assert page["errors"] == [] and not [a for a in page["alerts"] if "cannot be shown" in a]
    assert "Where the time went" not in page["text"] and "One pull request" not in page["text"]
    # For the newest night, latest.json has the address of the run.
    assert "hil: failed, 1 failed test." in page["text"] and "Run time, by job" in page["text"]
    assert show(f"{address}?project=bridle")["canvases"] == 4
