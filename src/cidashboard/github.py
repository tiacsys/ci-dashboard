# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Read from the REST API of GitHub, with the standard library."""

import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://api.github.com"
TIMEOUT_S = 30


class GitHubError(Exception):
    """A request to GitHub failed."""


class NotFound(GitHubError):
    """GitHub does not have this, or the token cannot see it."""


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
        request = self.request(path, params)
        try:
            with self._opener.open(request, timeout=TIMEOUT_S) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise NotFound(f"{path}: not found") from None
            raise GitHubError(f"{path}: HTTP {error.code}{self._hint(error)}") from None
        except urllib.error.URLError as error:
            raise GitHubError(f"{path}: no connection ({error.reason})") from None
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
            # Only the kind of the error. Its text can contain the request headers.
            raise GitHubError(f"{path}: broken answer ({type(error).__name__})") from None

    def _hint(self, error: urllib.error.HTTPError) -> str:
        used_up = error.headers.get("x-ratelimit-remaining") == "0"
        if not (used_up or error.code == 429 or error.headers.get("retry-after")):
            return ""
        more = "try again later" if self._token else "set GH_TOKEN for a higher limit"
        return f" (the request limit is used up: {more})"
