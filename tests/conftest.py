# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Tests use stored answers of GitHub and never the network."""

import io
import json
import socket
import zipfile
from pathlib import Path

import pytest

from cidashboard.github import NotFound

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "github"
REPORTS = Path(__file__).parent / "fixtures" / "reports"


def archive(files: dict[str, bytes | str]) -> bytes:
    """A zip file such as an artifact of GitHub."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for name, data in files.items():
            zip_file.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)


class Recorded:
    """Answers like `GitHub.get`, from the stored answers. Filters runs by event."""

    def __init__(self, file: str = "answers.json") -> None:
        self.answers = json.loads((FIXTURES / file).read_text("utf-8"))
        self.calls: list[tuple[str, dict]] = []

    def download(self, path: str, limit: int, digest: str | None = None) -> bytes:
        """Every artifact holds the report of the HiL or of the acceptance test."""
        self.calls.append((path, {}))
        return archive({"twister.xml": (REPORTS / "twister-acceptance.xml").read_bytes()})

    def get(self, path: str, **params: object):
        self.calls.append((path, params))
        if path not in self.answers:
            raise NotFound(f"{path}: not found")
        answer = self.answers[path]
        if "event" in params:
            found = [run for run in answer["workflow_runs"] if run["event"] == params["event"]]
            return {"workflow_runs": found}
        return answer


@pytest.fixture
def github() -> Recorded:
    return Recorded()
