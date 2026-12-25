# SPDX-License-Identifier: LGPL-3.0-only
"""Stands in for github_api.Api: the repository is a few dictionaries."""
import copy

from github_api import ApiError


class FakeApi:
    def __init__(self):
        self.issues = {}

    def add_issue(self, number, body, labels=("pack",), state="open", user=(1, "some-player"), **more):
        self.issues[number] = {"number": number, "body": body, "state": state,
                               "labels": [{"name": name} for name in labels],
                               "user": {"id": user[0], "login": user[1]},
                               "created_at": "2026-12-25T13:32:31Z", **more}

    def get(self, path, **query):
        kind, _, rest = path.partition("/")
        if kind == "issues" and rest.isdigit() and int(rest) in self.issues:
            return copy.deepcopy(self.issues[int(rest)])
        raise ApiError(404, f"GET {path}")
