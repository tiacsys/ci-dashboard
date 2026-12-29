# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import http.client
import io
import urllib.error
import urllib.request
from email.message import Message

import pytest

from cidashboard.github import GitHub, GitHubError, NotFound, RateLimited, TooLarge, _Redirect


def test_request():
    request = GitHub("secret").request("/repos/tiacsys/a b", {"branch": "main"})
    assert request.full_url == "https://api.github.com/repos/tiacsys/a%20b?branch=main"
    assert request.get_method() == "GET"
    assert request.unredirected_hdrs["Authorization"] == "Bearer secret"
    assert "Authorization" not in request.headers


def test_request_without_token():
    assert not GitHub().request("/repos/tiacsys/a", {}).unredirected_hdrs


@pytest.mark.parametrize(
    ("code", "remaining", "kind", "message"),
    [
        (404, None, NotFound, "not found"),
        (500, None, GitHubError, "HTTP 500"),
        (403, "0", RateLimited, "request limit"),
        (429, None, RateLimited, "request limit"),
    ],
)
def test_errors(monkeypatch, code, remaining, kind, message):
    headers = Message()
    if remaining:
        headers["x-ratelimit-remaining"] = remaining

    def fail(self, request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, "no", headers, io.BytesIO())

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fail)
    with pytest.raises(kind, match=message) as raised:
        GitHub("secret").get("/repos/tiacsys/a")
    assert "secret" not in str(raised.value)


def answer_with(monkeypatch, result):
    def open_(self, request, timeout):
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(result)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_)


def test_answer(monkeypatch):
    answer_with(monkeypatch, b'{"a": 1}')
    assert GitHub().get("/a") == {"a": 1}


@pytest.mark.parametrize(
    "result",
    [
        b"<html>",
        b"[" * 100_000,
        http.client.IncompleteRead(b""),
        http.client.BadStatusLine("x"),
        ValueError("Invalid header value b'Bearer secret'"),
        TimeoutError(),
    ],
)
def test_broken_answer(monkeypatch, result):
    answer_with(monkeypatch, result)
    with pytest.raises(GitHubError, match="/a: broken answer") as raised:
        GitHub("secret").get("/a")
    assert "secret" not in str(raised.value)


def test_no_connection(monkeypatch):
    answer_with(monkeypatch, urllib.error.URLError("name not known"))
    with pytest.raises(GitHubError, match="no connection .name not known."):
        GitHub().get("/a")


@pytest.mark.parametrize("token", ["secret\n", " secret\r\n"])
def test_token_with_a_line_break(token):
    request = GitHub(token).request("/a", {})
    assert request.unredirected_hdrs["Authorization"] == "Bearer secret"


@pytest.mark.parametrize("token", ["sec\nret", "sec ret", "s\u00e9cret"])
def test_token_with_a_wrong_character(token):
    with pytest.raises(GitHubError) as raised:
        GitHub(token)
    assert "sec" not in str(raised.value)


@pytest.mark.parametrize(
    ("url", "sent"),
    [
        ("https://api.github.com/repositories/1", True),
        ("https://api.github.com.example.org/a", False),
        ("https://example.org/a", False),
    ],
)
def test_token_after_a_redirect(url, sent):
    request = GitHub("secret").request("/repos/tiacsys/a", {})
    new = _Redirect().redirect_request(request, None, 301, "moved", Message(), url)
    assert ("Authorization" in new.unredirected_hdrs) == sent
    assert "Authorization" not in new.headers


@pytest.mark.parametrize(
    "fault",
    [
        http.client.RemoteDisconnected("closed"),
        urllib.error.HTTPError("u", 502, "bad", Message(), io.BytesIO()),
    ],
)
def test_one_short_fault_is_tried_again(monkeypatch, fault):
    results = [fault, b"1"]

    def open_(self, request, timeout):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(result)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_)
    assert GitHub().get("/a") == 1


def test_download(monkeypatch):
    answer_with(monkeypatch, b"abc")
    sha256 = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert GitHub().download("/a", 3, sha256) == b"abc"
    with pytest.raises(TooLarge):
        GitHub().download("/a", 2)
    with pytest.raises(GitHubError, match="not complete"):
        GitHub().download("/a", 3, "sha256:00")
