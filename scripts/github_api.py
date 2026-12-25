# SPDX-License-Identifier: LGPL-3.0-only
"""A small client for GitHub's API, the download of a file from an issue, and that of a website's file.

None follows a redirect by itself: the API's token must never reach another host, and an issue's file
comes from GitHub's own two hosts only.
"""
import http.client
import json
import os
import time
from urllib.parse import urlencode, urlsplit

from check_packs import for_log
from packlib import PackError

SECONDS = 30  # for one call, and for a whole download
PAGE = 100
MAX_REDIRECTS = 2
FIRST_HOST, STORE_HOST = "github.com", "objects.githubusercontent.com"
_REDIRECTS = (301, 302, 303, 307, 308)
_AGENT = {"User-Agent": "pack-library"}


class ApiError(Exception):
    """GitHub didn't do what was asked. Nothing here is the submitter's fault."""

    def __init__(self, status: int, text: str):
        super().__init__(f"GitHub answered {status}: {text}")
        self.status = status


class Api:
    """Paths are those under /repos/<repo>/. In a workflow both values come from the environment."""

    def __init__(self, repo: str | None = None, token: str | None = None):
        self.repo = repo or os.environ["GITHUB_REPOSITORY"]
        self._base = f"/repos/{self.repo}/"
        self._headers = {**_AGENT, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                         "Authorization": f"Bearer {token or os.environ['GITHUB_TOKEN']}"}

    def get(self, path: str, /, **query):
        return self._ask("GET", path + _query(query), None)[0]

    def get_all(self, path: str, /, **query) -> list:
        """Every page of a list. Only the Link header says which is the last: any page can be short."""
        found, page, more = [], 1, True
        while more:
            part, link = self._ask("GET", path + _query({**query, "per_page": PAGE, "page": page}), None)
            found += part
            page, more = page + 1, 'rel="next"' in link
        return found

    def send(self, method: str, path: str, body: dict | None):
        return self._ask(method, path, body)[0]

    def _ask(self, method: str, path: str, body: dict | None) -> tuple:
        """The answer, and its Link header."""
        data = None if body is None else json.dumps(body).encode()
        headers = self._headers if data is None else {**self._headers, "Content-Type": "application/json"}
        connection = _connect("api.github.com", SECONDS)
        try:
            connection.request(method, self._base + path, data, headers)
            answer = connection.getresponse()
            text = answer.read()
        finally:
            connection.close()
        if not 200 <= answer.status < 300:
            why = for_log(text[:500].decode("utf-8", "replace"))  # it can repeat what a player wrote
            raise ApiError(answer.status, f"{method} {path} {why}")
        return json.loads(text) if text else None, answer.getheader("Link", "")


class Once:
    """An Api that only reads, and asks GitHub for each thing once. What it gives mustn't be changed.

    GitHub allows a workflow 1,000 questions an hour, and many packs can come from one pull request.
    """

    def __init__(self, api):
        self.repo, self._api, self._seen = api.repo, api, {}

    def get(self, path: str, /, **query):
        return self._once("get", path, query)

    def get_all(self, path: str, /, **query) -> list:
        return self._once("get_all", path, query)

    def _once(self, how: str, path: str, query: dict):
        key = (how, path, _query(query))
        if key not in self._seen:
            self._seen[key] = getattr(self._api, how)(path, **query)
        return self._seen[key]


def _query(values: dict) -> str:
    return "?" + urlencode(values) if values else ""


def download(url: str, limit: int) -> bytes:
    """The file at an issue's upload address, at most limit bytes long.

    A PackError is for the submitter. Anything else means that GitHub or the network had a problem.
    """
    end = _now() + SECONDS
    hosts = (FIRST_HOST,)
    for _ in range(MAX_REDIRECTS + 1):
        host, path = _place(url, hosts)
        connection = _connect(host, _left(end))
        try:
            connection.request("GET", path, headers=_AGENT)
            answer = connection.getresponse()
            if answer.status == 200:
                return _read(answer, limit, end)
        finally:
            connection.close()
        if answer.status in (404, 410):
            raise PackError("The pack's file isn't there any more. Drag it into the form again.")
        if answer.status not in _REDIRECTS:
            raise ApiError(answer.status, "the pack's file")
        url, hosts = answer.getheader("Location", ""), (STORE_HOST,)
    raise ApiError(answer.status, "the pack's file is redirected too often")


def fetch(host: str, path: str, limit: int) -> bytes:
    """A file of a website, at most limit bytes long."""
    end = _now() + SECONDS
    connection = _connect(host, SECONDS)
    try:
        connection.request("GET", path, headers=_AGENT)
        answer = connection.getresponse()
        if answer.status not in (200, 206):  # 206: the maps' answer when some ids don't exist
            raise ApiError(answer.status, host)
        return _read(answer, limit, end)
    finally:
        connection.close()


def _place(url: str, hosts: tuple[str, ...]) -> tuple[str, str]:
    try:
        parts = urlsplit(url)
    except ValueError:
        parts = urlsplit("")
    if parts.scheme != "https" or parts.netloc not in hosts:  # netloc: so no other port and no user either
        raise ApiError(0, "the pack's file is at a place that isn't allowed")
    return parts.netloc, parts.path + ("?" + parts.query if parts.query else "")


def _read(answer, limit: int, end: float) -> bytes:
    data = b""
    while len(data) <= limit:
        _left(end)
        part = _read_some(answer, limit + 1 - len(data))
        if not part:
            break
        data += part
    if len(data) > limit:
        raise PackError(f"The file is too big: at most {limit // (1024 * 1024)} MB.")
    if answer.length:  # what should still have come
        raise ApiError(answer.status, "the pack's file ended too early")
    return data


def _left(end: float) -> float:
    left = end - _now()
    if left <= 0:
        raise TimeoutError("The download of the pack's file took too long")
    return left


# Replaced in the tests.

def _connect(host: str, timeout: float) -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(host, timeout=timeout)


def _read_some(answer, size: int) -> bytes:
    return answer.read1(size)  # what's there, so that a slow server can't hold it up


_now = time.monotonic
