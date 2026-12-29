# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Read from the REST API of GitHub, with the standard library."""

import hashlib
import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://api.github.com"
TIMEOUT_S = 30
TRIES = 2  # a connection sometimes breaks, or GitHub has a short fault


class GitHubError(Exception):
    """A request to GitHub failed."""


class NotFound(GitHubError):
    """GitHub does not have this, or the token cannot see it."""


class RateLimited(GitHubError):
    """The request limit is used up."""


class TooLarge(GitHubError):
    """A download is larger than the limit."""


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Send the token again only if the new address is the API of GitHub."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        token = req.unredirected_hdrs.get("Authorization")
        if new is not None and token and new.full_url.startswith(API + "/"):
            new.add_unredirected_header("Authorization", token)
        return new


class GitHub:
    """A read-only client. It only sends GET requests."""

    def __init__(self, token: str | None = None) -> None:
        # A file or a variable often has a line break at its end.
        token = (token or "").strip()
        if not re.fullmatch(r"[!-~]*", token):
            # Do not show the token.
            raise GitHubError("the token has a space or another character that it cannot have")
        self._token = token
        self._opener = urllib.request.build_opener(_Redirect)

    def request(self, path: str, params: dict[str, object]) -> urllib.request.Request:
        url = API + urllib.parse.quote(path)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, method="GET")
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("User-Agent", "ci-dashboard")
        if self._token:
            # urllib does not copy this header to another address. See _Redirect.
            request.add_unredirected_header("Authorization", f"Bearer {self._token}")
        return request

    def get(self, path: str, **params: object) -> Any:
        """Return the decoded JSON answer for `path`."""
        return self._send(path, params, json.load)

    def download(self, path: str, limit: int, digest: str | None = None) -> bytes:
        """Return the bytes of a file, at most `limit`. NotFound if GitHub deleted it."""
        data = self._send(path, {}, lambda answer: answer.read(limit + 1))
        if len(data) > limit:
            raise TooLarge(f"{path}: more than {limit} bytes")
        sha256 = "sha256:" + hashlib.sha256(data).hexdigest()
        if digest and digest.startswith("sha256:") and digest != sha256:
            raise GitHubError(f"{path}: the download is not complete")
        return data

    def _send(self, path: str, params: dict[str, object], take) -> Any:
        request = self.request(path, params)
        for attempt in range(1, TRIES + 1):
            last = attempt == TRIES
            try:
                with self._opener.open(request, timeout=TIMEOUT_S) as answer:
                    return take(answer)
            except urllib.error.HTTPError as error:
                if error.code in (404, 410):
                    raise NotFound(f"{path}: not found") from None
                if last or error.code < 500:
                    hint = self._hint(error)
                    kind = RateLimited if hint else GitHubError
                    raise kind(f"{path}: HTTP {error.code}{hint}") from None
            except urllib.error.URLError as error:
                if last:
                    raise GitHubError(f"{path}: no connection ({error.reason})") from None
            except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
                if last:
                    # Only the kind of the error. Its text can contain the request headers.
                    kind = type(error).__name__
                    raise GitHubError(f"{path}: broken answer ({kind})") from None

    def _hint(self, error: urllib.error.HTTPError) -> str:
        used_up = error.headers.get("x-ratelimit-remaining") == "0"
        if not (used_up or error.code == 429 or error.headers.get("retry-after")):
            return ""
        more = "try again later" if self._token else "set GH_TOKEN for a higher limit"
        return f" (the request limit is used up: {more})"
