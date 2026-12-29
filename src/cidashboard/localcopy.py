# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Answer from a local copy of a repo, for what GitHub has deleted.

GitHub deletes reports after some weeks, and later the steps of old jobs. A copy
made before that has them. The collector reads through this class in the same
way as from GitHub, so both give the same files. The folder has:

- `runs-main.jsonl`: one run of `main` in each line, as the API gives it
- `jobs/<run id>.json`: the answer with the jobs of the last attempt
- `artifacts.tsv`: id, name, size, created, expires, run id, branch
- `zip/<artifact id>.zip`: the artifacts

What the copy does not have comes from GitHub, also for a zip that is missing or
damaged, and for a jobs file that is not of its run. The visibility of a repo always
comes from GitHub.
"""

import datetime
import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from . import reports
from .github import GitHub, NotFound, TooLarge
from .runs import PULL, all_items

_JOBS = re.compile(r"/repos/(.+?)/actions/runs/(\d+)/attempts/(\d+)/jobs")
_ARTIFACTS = re.compile(r"/repos/(.+?)/actions/runs/(\d+)/artifacts")
_ZIP = re.compile(r"/repos/(.+?)/actions/artifacts/(\d+)/zip")
_RUNS = re.compile(r"/repos/(.+?)/actions/workflows/([^/]+)/runs")


class LocalCopy:
    """Has `get` and `download` like `GitHub`."""

    def __init__(self, github: GitHub, folder: Path) -> None:
        self.github = github
        self.folder = folder
        lines = (folder / "runs-main.jsonl").read_text("utf-8").splitlines()
        self.runs = [json.loads(line) for line in lines if line]
        if not self.runs:
            raise ValueError("runs-main.jsonl is empty")
        # The address of a run is https://github.com/<owner>/<name>/actions/runs/<id>.
        self.repo = "/".join(self.runs[0]["html_url"].split("/")[3:5])

        self.artifacts: dict[int, list[dict[str, Any]]] = {}
        self.sound: set[int] = set()  # the artifacts with a good zip
        self.damaged: list[int] = []
        for line in (folder / "artifacts.tsv").read_text("utf-8").splitlines():
            number, name, size, created, _, run, _ = line.split("\t")
            if not self._zip(int(number)).is_file():
                continue
            if not _is_sound(self._zip(int(number))):
                self.damaged.append(int(number))
                continue
            self.sound.add(int(number))
            self.artifacts.setdefault(int(run), []).append(
                {
                    "id": int(number),
                    "name": name,
                    "size_in_bytes": int(size),
                    "created_at": created,
                    "expired": False,
                }
            )

    def _zip(self, artifact: int) -> Path:
        return self.folder / "zip" / f"{artifact}.zip"

    def get(self, path: str, **params: object) -> Any:
        # The copy has only runs of main.
        found = _RUNS.fullmatch(path)
        if found and found[1] == self.repo and params.get("event") != PULL:
            return self._runs(path, found[2], params)
        if (found := _JOBS.fullmatch(path)) and found[1] == self.repo:
            jobs = self._jobs(int(found[2]), int(found[3]))
            if jobs is not None:
                return {"jobs": jobs if params.get("page", 1) == 1 else jobs[100:]}
        found = _ARTIFACTS.fullmatch(path)
        if found and found[1] == self.repo and int(found[2]) in self.artifacts:
            # All on the first page.
            if params.get("page", 1) != 1:
                return {"artifacts": []}
            return {"artifacts": self._artifacts(path, int(found[2]))}
        return self.github.get(path, **params)

    def download(self, path: str, limit: int, digest: str | None = None) -> bytes:
        found = _ZIP.fullmatch(path)
        if found and found[1] == self.repo and int(found[2]) in self.sound:
            file = self._zip(int(found[2]))
            if file.stat().st_size > limit:
                raise TooLarge(f"{path}: more than {limit} bytes")
            data = file.read_bytes()
            if digest is None or digest == f"sha256:{hashlib.sha256(data).hexdigest()}":
                return data
        return self.github.download(path, limit, digest)

    def _artifacts(self, path: str, run: int) -> list[dict[str, Any]]:
        """The artifacts of GitHub and of the copy. The copy still has the deleted ones."""
        try:
            listed = all_items(self.github, path, "artifacts")
        except NotFound:
            listed = []
        found = {artifact["id"]: artifact for artifact in listed}
        for artifact in self.artifacts[run]:
            found[artifact["id"]] = found.get(artifact["id"], artifact) | {"expired": False}
        return list(found.values())

    def _jobs(self, run: int, attempt: int) -> list[dict[str, Any]] | None:
        """The jobs of the copy, if it has all results of this attempt."""
        file = self.folder / "jobs" / f"{run}.json"
        if not file.is_file():
            return None
        try:
            jobs = json.loads(file.read_text("utf-8"))["jobs"]
            complete = all(
                job["run_id"] == run
                and job["status"] == "completed"
                and job["run_attempt"] == attempt
                for job in jobs
            )
        except (ValueError, KeyError, TypeError):
            return None
        return jobs if jobs and complete else None

    def _runs(self, path: str, workflow: str, params: dict[str, object]) -> dict[str, Any]:
        """The runs that GitHub lists, and those that only the copy has."""
        answer = self.github.get(path, **params)
        if params.get("page", 1) != 1:
            return answer
        since = str(params.get("created", ">=2000-01-01")).removeprefix(">=")
        datetime.date.fromisoformat(since)
        listed = {run["id"] for run in answer["workflow_runs"]}
        # A run of these events on main is always a run of the repo itself. The
        # copy does not say it, so add it.
        more = [
            run | {"head_repository": {"full_name": self.repo}}
            for run in self.runs
            if run["path"].rsplit("/", 1)[-1] == workflow
            and run["event"] == params.get("event")
            and run["head_branch"] == params.get("branch")
            and run["status"] == params.get("status")
            and run["created_at"][:10] >= since
            and run["id"] not in listed
        ]
        return answer | {"workflow_runs": answer["workflow_runs"] + more}


def _is_sound(file: Path) -> bool:
    """Can all of the zip be read? Too large ones are refused later."""
    try:
        if file.stat().st_size > reports.MAX_ZIP:
            return True
        with zipfile.ZipFile(file) as archive:
            if sum(member.file_size for member in archive.infolist()) > reports.MAX_UNPACKED:
                return True
            return archive.testzip() is None
    except Exception:  # a damaged file can raise many kinds of error
        return False
