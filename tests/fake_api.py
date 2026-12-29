# SPDX-License-Identifier: LGPL-3.0-only
"""Stands in for github_api.Api: a repository with issues, comments, branches, pull requests and statuses.

It refuses what GitHub refuses: texts that are too long, a second pull request from the same branch, a
branch that would lose commits without "force". writes holds every change asked for, in order.
"""
import base64
import copy
import hashlib
import json

from github_api import ApiError

BOT = {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"}


def _sha(*parts):
    return hashlib.sha1(repr(parts).encode()).hexdigest()


def _blob_sha(data):
    """What git calls a file."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _user(user):
    return {"id": user[0], "login": user[1], "type": "Bot" if user[0] == BOT["id"] else "User"}


class FakeApi:
    repo = "Marthisdil/packs"

    def __init__(self, files=None):
        self.issues, self.comments, self.pulls, self.statuses, self.writes = {}, [], {}, [], []
        self.reviews, self.permissions, self.releases, self.tags, self._from = {}, {}, [], set(), {}
        self._trees, self._blobs, self.commits, self.branches = {}, {}, {}, {}
        self.commit_to_main({"packs/retired.json": b"{}\n", "README.md": b"Hi\n", **(files or {})})
        self.writes.clear()

    # --- What the tests set up and look at ---

    def add_issue(self, number, body, labels=("pack",), state="open", user=(1, "some-player"), **more):
        self.issues[number] = {"number": number, "body": body, "state": state,
                               "labels": [{"name": name} for name in labels],
                               "user": _user(user),
                               "created_at": "2026-12-25T13:32:31Z", **more}

    def commit_to_main(self, files, removed=()):
        old = self.files("main") if "main" in self.branches else {}
        new = {path: data for path, data in {**old, **files}.items() if not path.startswith(tuple(removed) or ("\0",))}
        parents = [self.branches["main"]] if old else []
        self.branches["main"] = self._add_commit(self._add_tree(new), parents, "By hand")

    def files(self, branch):
        """{path: bytes} of a branch."""
        return self._trees[self.commits[self.branches[branch]]["tree"]]

    def add_pull(self, branch, user, base="main", repo=repo):
        """A pull request that wasn't made by apply. user is an (id, name)."""
        self.push(branch)
        number = 100 + len(self.pulls)
        self.pulls[number] = {"number": number, "branch": branch, "base": base, "state": "open", "merged_at": None,
                              "repo": repo, "title": "By hand", "body": "", "user": _user(user)}
        return number

    def push(self, branch):
        """A new commit on a branch."""
        head = self.branches.get(branch, self.branches["main"])
        self.branches[branch] = self._add_commit(self.commits[head]["tree"], [head], "More")

    def add_review(self, number, user, state="APPROVED", kind="User"):
        """A review of what the pull request holds now. Changing its state to DISMISSED is what GitHub does."""
        review = {"id": 1 + sum(map(len, self.reviews.values())), "user": user and {**_user(user), "type": kind},
                  "state": state, "commit_id": self._head(self.pulls[number])}
        self.reviews.setdefault(number, []).append(review)
        return review

    def merge(self, number, by=(98221, "Marthisdil")):
        pull = self.pulls[number]
        pull["merged_by"] = _user(by)
        before = self.files("main")
        base = self._trees[self.commits[self.commits[self._head(pull)]["parents"][0]]["tree"]]
        changed = {path: data for path, data in self._trees[self.commits[self._head(pull)]["tree"]].items()
                   if base.get(path) != data}
        gone = set(base) - set(self._trees[self.commits[self._head(pull)]["tree"]])
        assert all(before.get(path) == base.get(path) for path in {*changed, *gone}), "a conflict"
        self.commit_to_main(changed, removed=gone)
        self._from[self.branches["main"]] = [number]
        pull.update(state="closed", merged_at="2026-12-25T14:00:00Z")

    def add_release(self, tag, assets=(), draft=False, data=b"", downloads=0):
        """data is what's in its files."""
        file = {"state": "uploaded", "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                "download_count": downloads}
        release = {"id": 1 + max([one["id"] for one in self.releases], default=0), "tag_name": tag, "draft": draft,
                   "assets": [{"name": name, **file} for name in assets]}
        self.releases.append(release)
        if not draft:
            self.tags.add(tag)
        return release

    def status(self, sha):
        """{context: state}, the newest of each."""
        return {one["context"]: one["state"] for one in self.statuses if one["sha"] == sha}

    # --- The API ---

    def get(self, path, /, **query):
        answer = self._get(path.split("/"), query)
        if answer is None:
            raise ApiError(404, f"GET {path}")
        return copy.deepcopy(answer)

    def get_all(self, path, /, **query):
        answer = self.get(path, **query)
        assert isinstance(answer, list), path
        return answer

    def send(self, method, path, body):
        self.writes.append((method, path, copy.deepcopy(body)))
        json.dumps(body).encode()
        return copy.deepcopy(self._send(method, path.split("/"), body))

    def _get(self, path, query):
        match path:
            case ["issues"]:
                return [issue for issue in self.issues.values() if query["state"] in ("all", issue["state"])
                        and query["labels"] in [label["name"] for label in issue["labels"]]]
            case ["releases"]:
                return self.releases
            case ["commits"]:
                return [{"sha": sha} for sha in self._touching(query["path"], query["sha"])][:query["per_page"]]
            case ["commits", sha, "pulls"]:
                return [self._shown(self.pulls[number]) for number in self._from.get(sha, [])]
            case ["pulls", number, "files"]:
                return [{"filename": path} for path in self._changed(self._head(self.pulls[int(number)]))]
            case ["issues", number]:
                return self.issues.get(int(number))
            case ["issues", number, "comments"]:
                return [one for one in self.comments if one["issue"] == int(number)]
            case ["git", "ref", "heads", branch]:
                return {"object": {"sha": self.branches[branch]}} if branch in self.branches else None
            case ["git", "commits", sha]:
                commit = self.commits.get(sha)
                return commit and {"sha": sha, "tree": {"sha": commit["tree"]},
                                   "parents": [{"sha": parent} for parent in commit["parents"]]}
            case ["git", "trees", sha]:
                return self._tree(sha, query.get("recursive"))
            case ["git", "blobs", sha]:
                return {"encoding": "base64", "content": base64.encodebytes(self._blobs[sha]).decode()}
            case ["pulls"]:
                assert query["state"] == "all"
                owner, _, branch = query["head"].partition(":")
                assert owner == self.repo.split("/")[0]
                return [self._shown(pull) for pull in self.pulls.values() if pull["branch"] == branch]
            case ["pulls", number]:
                pull = self.pulls.get(int(number))
                return pull and {**self._shown(pull), "merged_by": pull.get("merged_by")}
            case ["pulls", number, "reviews"]:
                return self.reviews.get(int(number), [])
            case ["collaborators", name, "permission"]:
                number, permission = self.permissions.get(name, (0, "read"))
                return {"permission": permission, "user": {"id": number, "login": name}}
            case ["commits", sha, "status"]:
                return {"statuses": [{"context": name, "state": state} for name, state in self.status(sha).items()]}
            case ["compare", what]:
                base, _, sha = what.partition("...")
                known = self._history(self.branches[base])
                return {"status": "identical" if sha == self.branches[base] else
                        "behind" if sha in known else "diverged"}
        raise AssertionError(f"GET {'/'.join(path)}")

    def _send(self, method, path, body):
        match [method, *path]:
            case ["POST", "git", "trees"]:
                files = dict(self._trees[body["base_tree"]])
                for entry in body["tree"]:
                    assert entry["mode"] == "100644" and entry["type"] == "blob"
                    if "sha" in entry:  # without a file of that name GitHub refuses it
                        assert set(entry) == {"path", "mode", "type", "sha"} and entry["sha"] is None
                        self._refuse(entry["path"] not in files)
                        del files[entry["path"]]
                    else:
                        assert set(entry) == {"path", "mode", "type", "content"}
                        files[entry["path"]] = entry["content"].encode()
                return {"sha": self._add_tree(files)}
            case ["POST", "git", "commits"]:
                return {"sha": self._add_commit(body["tree"], body["parents"], body["message"])}
            case ["POST", "git", "refs"]:
                branch = body["ref"].removeprefix("refs/heads/")
                self._refuse(branch in self.branches)
                self.branches[branch] = body["sha"]
                return {}
            case ["PATCH", "git", "refs", "heads", branch]:
                old = self.branches[branch]
                self._refuse(not body.get("force") and old not in self._history(body["sha"]))
                self.branches[branch] = body["sha"]
                return {}
            case ["DELETE", "git", "refs", "heads", branch]:
                self._refuse(branch not in self.branches)
                del self.branches[branch]
                return None
            case ["DELETE", "git", "refs", "tags", tag]:
                self._refuse(tag not in self.tags)
                self.tags.remove(tag)
                for release in self.releases:  # GitHub makes a draft of a release without its tag
                    release["draft"] = release["draft"] or release["tag_name"] == tag
                return None
            case ["DELETE", "releases", number]:
                assert int(number) in [release["id"] for release in self.releases]
                self.releases = [release for release in self.releases if release["id"] != int(number)]
                return None
            case ["POST", "issues"]:
                self._refuse(len(body["title"]) > 256 or len(body["body"]) > 65536)
                number = 1000 + len(self.issues)
                self.add_issue(number, body["body"], body["labels"], user=(BOT["id"], BOT["login"]),
                               title=body["title"])
                return self.issues[number]
            case ["PATCH", "issues", number]:
                self.issues[int(number)].update(body)
                return self.issues[int(number)]
            case ["PUT", "issues", number, "labels"]:  # these and no others; GitHub makes the ones it doesn't know
                self._refuse(any(len(name) > 50 for name in body["labels"]))
                self.issues[int(number)]["labels"] = [{"name": name} for name in body["labels"]]
                return self.issues[int(number)]["labels"]
            case ["POST", "actions", "workflows", "publish.yml", "dispatches"]:
                assert body == {"ref": "main"}
                return None
            case ["POST", "pulls"]:
                self._refuse(any(pull["branch"] == body["head"] and pull["repo"] == self.repo and pull["state"] == "open"
                                 for pull in self.pulls.values()) or body["head"] not in self.branches)
                number = 100 + len(self.pulls)
                self.pulls[number] = {"number": number, "branch": body["head"], "base": body["base"], "state": "open",
                                      "merged_at": None, "repo": self.repo, "title": "", "body": "", "user": BOT}
                return self._change(number, body)
            case ["PATCH", "pulls", number]:
                return self._change(int(number), body)
            case ["POST", "statuses", sha]:
                self._refuse(sha not in self.commits or len(body["description"]) > 140)
                self.statuses.append({"sha": sha, **body})
                return {}
            case ["POST", "issues", number, "comments"]:
                self._refuse(len(body["body"]) > 65536)
                self.comments.append({"id": 1 + len(self.comments), "issue": int(number), "user": BOT, **body})
                return {}
            case ["PATCH", "issues", "comments", number]:
                self._refuse(len(body["body"]) > 65536)
                self.comments[int(number) - 1].update(body)
                return {}
        raise AssertionError(f"{method} {'/'.join(path)}")

    @staticmethod
    def _refuse(wrong):
        if wrong:
            raise ApiError(422, "made up")

    def _change(self, number, body):
        pull = self.pulls[number]
        pull.update({key: body[key] for key in ("title", "body", "state") if key in body})
        self._refuse(len(pull["title"]) > 256 or len(pull["body"]) > 65536)
        if pull["state"] == "closed" and pull["branch"] in self.branches:
            pull["last"] = self.branches[pull["branch"]]
        return self._shown(pull)

    def _head(self, pull):
        return self.branches.get(pull["branch"], pull.get("last"))

    def _shown(self, pull):
        return {**{key: pull[key] for key in ("number", "state", "merged_at", "title", "body", "user")},
                "html_url": f"https://github.com/{self.repo}/pull/{pull['number']}", "base": {"ref": pull["base"]},
                "head": {"ref": pull["branch"], "sha": self._head(pull),
                         "repo": {"full_name": pull["repo"]} if pull["repo"] else None}}

    def _add_tree(self, files):
        sha = _sha(sorted(files.items()))
        self._trees[sha] = files
        return sha

    def _add_commit(self, tree, parents, message):
        sha = _sha(tree, parents, message, len(self.commits))
        self.commits[sha] = {"tree": tree, "parents": parents, "message": message}
        return sha

    def _changed(self, sha):
        """The files that a commit changed."""
        commit = self.commits[sha]
        new, old = self._trees[commit["tree"]], {}
        if commit["parents"]:
            old = self._trees[self.commits[commit["parents"][0]]["tree"]]
        return [path for path in {**old, **new} if old.get(path) != new.get(path)]

    def _touching(self, folder, sha):
        """The commits that changed something in a folder, newest first."""
        while sha:
            if any(path.startswith(folder + "/") for path in self._changed(sha)):
                yield sha
            sha = next(iter(self.commits[sha]["parents"]), None)

    def _history(self, sha):
        found, waiting = set(), [sha]
        while waiting:
            one = waiting.pop()
            found.add(one)
            waiting += self.commits[one]["parents"]
        return found

    def _tree(self, sha, recursive=None):
        if sha not in self._trees:
            return None
        if recursive:
            folders = {path.rpartition("/")[0] for path in self._trees[sha] if "/" in path}
            return {"truncated": False, "tree": [
                *({"path": path, "type": "tree", "sha": "made up"} for path in folders),
                *({"path": path, "type": "blob", "sha": _blob_sha(data)} for path, data in self._trees[sha].items())]}
        below = {}
        for path, data in self._trees[sha].items():
            first, _, rest = path.partition("/")
            below.setdefault(first, {})[rest] = data
        entries = []
        for name, files in below.items():
            if "" in files:
                blob = _blob_sha(files[""])
                self._blobs[blob] = files[""]
                entries.append({"path": name, "type": "blob", "sha": blob})
            else:
                entries.append({"path": name, "type": "tree", "sha": self._add_tree(files)})
        return {"tree": entries, "truncated": False}
