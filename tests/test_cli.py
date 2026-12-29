# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
from cidashboard import cli

from .conftest import ROOT, Recorded


def run(*args):
    return cli.main(["check", "--projects", str(args[0]), *args[1:]])


def test_offline(capsys):
    assert run(ROOT / "projects.yaml", "--offline") == 0
    assert "correct" in capsys.readouterr().out


def test_wrong_file(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert run(tmp_path / "none.yaml") == 1
    assert capsys.readouterr().out.startswith("::error::")


def test_online(github, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(cli, "GitHub", lambda token: github)
    assert run(ROOT / "projects.yaml") == 0
    out = capsys.readouterr().out
    assert "warning: affirmatrix.jobs.tests" in out
    assert "2 projects: 0 errors, 1 warnings" in out


def test_errors_give_exit_code_1(github, capsys, monkeypatch):
    github.answers["/repos/tiacsys/bridle"]["private"] = True
    monkeypatch.setattr(cli, "GitHub", lambda token: github)
    assert run(ROOT / "projects.yaml") == 1
    assert "1 errors" in capsys.readouterr().out


def test_bad_token_is_not_shown(capsys, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret\nsecond")
    assert run(ROOT / "projects.yaml") == 1
    out = capsys.readouterr().out
    assert "the token has" in out and "secret" not in out


def test_collect(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(cli, "GitHub", lambda token: Recorded("runs.json"))
    args = ["collect", "--projects", str(ROOT / "projects.yaml"), "--data", str(tmp_path)]
    # affirmatrix has no stored answers: an error, and bridle is stored anyway.
    assert cli.main([*args, "--days", "3000"]) == 1
    out = capsys.readouterr().out
    assert "bridle: 8 new runs" in out
    assert "error: affirmatrix: " in out
