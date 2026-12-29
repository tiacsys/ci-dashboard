# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import pytest

from cidashboard import cli, projects

from .conftest import ROOT

PROJECTS = projects.load(ROOT / "projects.yaml")


def test_the_file_of_this_repo_is_correct():
    assert projects.load_exclusions(ROOT / "exclude.yaml", PROJECTS) == {}


def test_reason(tmp_path):
    path = tmp_path / "exclude.yaml"
    path.write_text("bridle:\n  - {run: 123, reason: The runner had no network.}\n")
    assert projects.load_exclusions(path, PROJECTS) == {
        ("bridle", 123): "The runner had no network."
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("other: []", "no project 'other'"),
        ("bridle: [{run: 123}]", "'reason' is a required property"),
        ("bridle: [{run: abc, reason: x}]", "bridle.0.run"),
        ("", "exclude.yaml"),
    ],
)
def test_wrong_file(tmp_path, text, message):
    path = tmp_path / "exclude.yaml"
    path.write_text(text)
    with pytest.raises(projects.ProjectsError, match=message):
        projects.load_exclusions(path, PROJECTS)


def test_check_reads_it(tmp_path, capsys):
    (tmp_path / "projects.yaml").write_text((ROOT / "projects.yaml").read_text())
    (tmp_path / "exclude.yaml").write_text("other: []")
    assert cli.main(["check", "--offline", "--projects", str(tmp_path / "projects.yaml")]) == 1
    assert "no project 'other'" in capsys.readouterr().out
