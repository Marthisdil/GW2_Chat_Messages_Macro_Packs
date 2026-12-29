# SPDX-License-Identifier: LGPL-3.0-only
"""What happens to a pack somebody sent with the form.

    py scripts/submission.py read <issue> <PackCheck.exe> <out folder>
    py scripts/submission.py apply <issue> <read's out folder>
    py scripts/submission.py withdraw <issue>

read has no right to write anything on GitHub. It reads the issue and its file or share code, checks them, and leaves
what it found in the out folder. apply believes none of that: it checks it again, answers in a comment,
and opens or updates the pack's pull request. withdraw closes that again when the issue is closed.
"""
import base64
import json
import re
import sys
from pathlib import Path

from check_packs import load_pin, run_check
from contents import contents_md, cut_md, md_code, md_list, points, points_md
from forms import SHARE, share_fields
from github_api import Api, ApiError, download
from packlib import MAX_FILE, SECTIONS, PackError, check_info, dump, make_id, marked, name_tree, sections, valid_id
from share_code import decode

MAX_NAMES = 32 * 1024  # of a pack in packs.json
LABEL = "pack"

FIELDS = {"name", "description", "type", "language", "tags", "author", "machine_translated", "update_of"}
MAX_RESULT = 16 * 1024 * 1024
MAX_TEXTS = 100  # errors, and things that were cleaned
MAX_TEXT = 4000  # characters of one
MAX_POINTS = 2000
MAX_ORIGINS = 10  # packs that a file came from
MAX_POST = 60_000  # characters of a comment or a pull request; GitHub takes 65,536
BOT_ID = 41898282  # the account github-actions[bot], which the workflows act as
MARK = "<!-- pack-check -->"
CHECK, REVIEW = "pack-check", "reviewer-check"  # the statuses

# --- read --------------------------------------------------------------------------------------


def read(api, issue: int, command: list[str], out: Path) -> None:
    """Writes out/result.json, and out/pack.json when the pack passed. command starts PackCheck.

    An error that isn't the submitter's leaves neither: then there's no answer to give.
    """
    out.mkdir(parents=True, exist_ok=True)
    for name in ("result.json", "pack.json"):
        (out / name).unlink(missing_ok=True)
    result = {"issue": issue, "ok": False, "errors": [], "cleaned": [], "points": [], "fields": {}}
    pack = None
    body = _open_submission(api, issue)["body"]  # as it is now, not as it was when the workflow started
    try:
        fields = share_fields(body)
        code, file_url = fields.pop("code"), fields.pop("file_url")
        data = decode(code) if code else download(file_url, MAX_FILE)
        result["fields"] = fields
        checked, pack = run_check(command, data, fields["name"], load_pin()["max_format"])
        result.update(errors=checked["errors"], cleaned=checked["cleaned"])
        if pack is not None:
            result["points"] = _look_at(json.loads(pack), checked["points"])
            result["points"] = [{"kind": "origin", "where": "", "text": f"The file came from the pack {pack_id}"}
                                for pack_id in origins(data) if pack_id != fields["update_of"]] + result["points"]
    except PackError as error:
        result["errors"], pack = [str(error)], None
    result["ok"] = pack is not None
    if pack is not None:
        (out / "pack.json").write_bytes(pack)
    (out / "result.json").write_bytes(dump(result))


def origins(sent: bytes) -> list[str]:
    """The ids of the packs that a sent file, or one of its top folders, was before: at most MAX_ORIGINS.

    PackCheck takes these marks out. They prove nothing: they're only a hint for the reviewer.
    """
    try:
        file = json.loads(sent)
    except (ValueError, RecursionError):
        return []
    found = [_marked_id(file)]
    for field in SECTIONS.values():
        holder = file.get(field) if isinstance(file, dict) else None
        children = holder.get("children") if isinstance(holder, dict) else None
        found += [_marked_id(child) for child in (children if isinstance(children, list) else ())]
    return list(dict.fromkeys(filter(None, found)))[:MAX_ORIGINS]


def _marked_id(node) -> str:
    mark = node.get("pack") if isinstance(node, dict) else None
    pack_id = mark.get("id") if isinstance(mark, dict) else None
    return pack_id if valid_id(pack_id) else ""


def _open_submission(api, issue: int) -> dict:
    found = api.get(f"issues/{issue}")
    if not _is_open(found):
        raise RuntimeError(f"Issue {issue} isn't an open one with the label {LABEL}")
    return found


def _is_open(found: dict) -> bool:
    return ("pull_request" not in found and found["state"] == "open"
            and LABEL in [label["name"] for label in found["labels"]])


def _look_at(pack: dict, checked: list[dict]) -> list[dict]:
    names = len(json.dumps(name_tree(pack), ensure_ascii=False, separators=(",", ":")).encode())
    if names > MAX_NAMES:
        raise PackError(f"The names of its folders, chains and macros are too long for the list: {names // 1024 + 1} KB "
                        f"together, at most {MAX_NAMES // 1024} KB. Use shorter names or fewer macros.")
    return points(pack, checked)


# --- apply -------------------------------------------------------------------------------------

def apply(api, issue: int, folder: Path) -> None:
    """Answers a submission. Doing it again with the same pack changes nothing, so an approval stays."""
    result, data = _load(folder, issue)
    found = api.get(f"issues/{issue}")
    if not _is_open(found):  # closed in the meantime: withdraw's turn
        return
    pulls = pulls_of(api, issue)
    if any(pull["merged_at"] for pull in pulls):
        post_comment(api, issue, "This pack is approved already, so a change to this issue isn't read any more. "
                 f"To change the pack, send a new version: use the form again, with its id under \"{SHARE['update_of']}\".")
        return
    pull = next((pull for pull in pulls if pull["state"] == "open"), None)
    errors, info = result["errors"], None
    if not errors:
        main, fields = Main(api), result["fields"]
        try:
            earlier = _earlier(main, fields["update_of"], found["user"]["id"])
        except PackError as error:
            errors = [str(error)]
        else:
            info = _info(fields, found, earlier, main)
            try:
                data = marked(data, info)
            except PackError as error:
                errors = [str(error)]
    if errors:
        if pull:
            set_status(api, pull["head"]["sha"], CHECK, "failure", "The issue has a comment that says why")
        post_comment(api, issue, _refused(errors, result["cleaned"]))
        return
    contents = contents_md(info, json.loads(data))
    head = _commit(api, main, issue, info, {"pack.json": data.decode(), "info.json": dump(info).decode(),
                                            "contents.md": contents})
    texts = {"title": f"Pack: {md_code(info['name'])}", "body": _pull_text(api, issue, info, result, contents)}
    if pull is None:
        pull = api.send("POST", "pulls", {"head": _branch(issue), "base": "main", **texts})
    elif texts != {key: pull[key] for key in texts}:
        api.send("PATCH", f"pulls/{pull['number']}", texts)
    states = {one["context"]: one["state"] for one in api.get(f"commits/{head}/status")["statuses"]}
    if states.get(CHECK) != "success":
        set_status(api, head, CHECK, "success", "The pack works in the addon")
    if REVIEW not in states:  # never again for the same commit: it may be approved by now
        set_status(api, head, REVIEW, "pending", "Waiting for an approval")
    post_comment(api, issue, _passed(pull, result["cleaned"]))


def set_status(api, sha: str, context: str, state: str, text: str) -> None:
    api.send("POST", f"statuses/{sha}", {"context": context, "state": state, "description": text})


def _load(folder: Path, issue: int) -> tuple[dict, bytes | None]:
    """read's two files. They could be anything, so whatever isn't exactly right stops the run."""
    result = _json(_file(folder / "result.json", MAX_RESULT))
    packed = folder / "pack.json"
    data = _file(packed, MAX_FILE) if packed.exists() else None
    _must(isinstance(result, dict) and set(result) == {"issue", "ok", "errors", "cleaned", "points", "fields"})
    _must(type(result["issue"]) is int and result["issue"] == issue)
    for name in ("errors", "cleaned"):
        _must(isinstance(result[name], list) and len(result[name]) <= MAX_TEXTS)
        _must(all(isinstance(text, str) and len(text) <= MAX_TEXT for text in result[name]))
    _must(isinstance(result["points"], list) and len(result["points"]) <= MAX_POINTS)
    for point in result["points"]:
        _must(isinstance(point, dict) and set(point) == {"kind", "where", "text"})
        _must(all(isinstance(text, str) for text in point.values()) and re.fullmatch("[a-z]{1,20}", point["kind"]))
    _must(type(result["ok"]) is bool and result["ok"] == (data is not None) == (not result["errors"]))
    if result["ok"]:
        fields = result["fields"]
        _must(isinstance(fields, dict) and set(fields) == FIELDS)
        _must(fields["update_of"] == "" or valid_id(fields["update_of"]))
        check_info(_with_fields(fields, id="any-pack", submitter={"id": 1, "name": "x"}, version=1, official=False,
                                added="2026-01-01T00:00:00Z", updated="2026-01-01T00:00:00Z"))
        pack = _json(data)
        _must(sections(pack) and pack["format"] <= load_pin()["max_format"])
    return result, data


def _must(good) -> None:
    if not good:
        raise RuntimeError("What the first job left isn't a result of it")


def _file(path: Path, limit: int) -> bytes:
    _must(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit)
    return path.read_bytes()


def _json(data: bytes):
    try:
        return json.loads(data.decode())
    except (ValueError, RecursionError):
        raise RuntimeError("What the first job left isn't JSON") from None


def _with_fields(fields: dict, **more) -> dict:
    """info.json from what the submitter filled in."""
    return {**{key: value for key, value in fields.items() if key != "update_of"}, **more}


class Main:
    """packs/ as it is on main now, and the commit that was."""

    def __init__(self, api):
        self._api = api
        self.sha = api.get("git/ref/heads/main")["object"]["sha"]
        self.tree = api.get(f"git/commits/{self.sha}")["tree"]["sha"]
        self._packs = self._entries(self._entries(self.tree)["packs"])
        self.retired = self._read(self._packs["retired.json"])  # {id: date}
        self.ids = {name for name in self._packs if valid_id(name)}

    def info(self, pack_id: str) -> dict:
        return self._read(self._entries(self.folder(pack_id))["info.json"])

    def folder(self, pack_id: str) -> str:
        """git's name for the pack's folder."""
        return self._packs[pack_id]

    def _entries(self, sha: str) -> dict[str, str]:
        return folder_entries(self._api, sha)

    def _read(self, sha: str):
        return read_json(self._api, sha)


def folder_entries(api, tree: str) -> dict[str, str]:
    """What's in a folder: {name: git's name for it}."""
    found = api.get(f"git/trees/{tree}")
    if found["truncated"]:
        raise RuntimeError("GitHub didn't list the whole folder")
    return {entry["path"]: entry["sha"] for entry in found["tree"]}


def read_json(api, blob: str):
    return json.loads(base64.b64decode(api.get(f"git/blobs/{blob}")["content"]))


def _earlier(main: Main, pack_id: str, account: int) -> dict | None:
    """info.json of the pack that gets a new version. A PackError is for the submitter."""
    if not pack_id:
        return None
    if pack_id in main.retired:
        raise PackError(f"The pack {pack_id} was taken down, and its id isn't used again. Leave "
                        f"\"{SHARE['update_of']}\" empty to send this one as a new pack.")
    if pack_id not in main.ids:
        raise PackError(f"There's no pack with the id {pack_id}. The website shows the id with the pack. Leave "
                        f"\"{SHARE['update_of']}\" empty for a new pack.")
    info = main.info(pack_id)
    if account != info["submitter"]["id"]:  # not even the owner, so a pack never changes hands
        raise PackError(f"A new version of {pack_id} has to come from the same GitHub account as the pack. Leave "
                        f"\"{SHARE['update_of']}\" empty to send yours as a new pack.")
    return info


def _info(fields: dict, issue: dict, earlier: dict | None, main: Main) -> dict:
    """The dates are the issue's, so that the same submission always gives the same file."""
    created = issue["created_at"]
    kept = {"id": earlier["id"], "version": earlier["version"] + 1, "added": earlier["added"],
            "official": earlier["official"]} if earlier else \
        {"id": make_id(fields["name"], main.ids | set(main.retired), issue["number"]), "version": 1, "added": created,
         "official": False}
    info = _with_fields(fields, **kept, updated=created,
                        submitter={"id": issue["user"]["id"], "name": issue["user"]["login"]})
    check_info(info)
    return info


# --- The branch and its pull request ---

def _branch(issue: int) -> str:
    return f"submission-{issue}"


def pulls_of(api, issue: int) -> list[dict]:
    """The pull requests of this submission."""
    return pulls_from(api, _branch(issue))


def pulls_from(api, branch: str) -> list[dict]:
    """The pull requests from this branch into main. A fork can have a branch of the same name."""
    return [pull for pull in api.get_all("pulls", head=f"{api.repo.split('/')[0]}:{branch}", state="all")
            if pull["head"]["ref"] == branch and pull["base"]["ref"] == "main"
            and (pull["head"]["repo"] or {}).get("full_name") == api.repo]


def head_of(api, branch: str) -> str | None:
    try:
        return api.get(f"git/ref/heads/{branch}")["object"]["sha"]
    except ApiError as error:
        if error.status != 404:
            raise
        return None


def commit_on_main(api, main: Main, branch: str, there: bool, tree: str, message: str) -> str:
    """A new commit on main as it is, with this tree. The branch gets it, whatever it held before."""
    made = api.send("POST", "git/commits", {"message": message, "tree": tree, "parents": [main.sha]})["sha"]
    if there:
        api.send("PATCH", f"git/refs/heads/{branch}", {"sha": made, "force": True})
    else:
        api.send("POST", "git/refs", {"ref": f"refs/heads/{branch}", "sha": made})
    return made


def _commit(api, main: Main, issue: int, info: dict, files: dict[str, str]) -> str:
    """The branch's commit with these files: the one that's there if it's just that, else a new one on main."""
    entries = [{"path": f"packs/{info['id']}/{name}", "mode": "100644", "type": "blob", "content": text}
               for name, text in files.items()]

    def tree_on(tree):
        return api.send("POST", "git/trees", {"base_tree": tree, "tree": entries})["sha"]

    head = head_of(api, _branch(issue))
    if head:
        there = api.get(f"git/commits/{head}")
        parents = [parent["sha"] for parent in there["parents"]]
        if len(parents) == 1 and api.get(f"compare/main...{parents[0]}")["status"] in ("identical", "behind") \
                and tree_on(api.get(f"git/commits/{parents[0]}")["tree"]["sha"]) == there["tree"]["sha"]:
            return head
    return commit_on_main(api, main, _branch(issue), head is not None, tree_on(main.tree),
                          f"Add {info['id']}, version {info['version']}")


# --- The texts: a player's words only through md_code, md_list and cut_md ---

def _pull_text(api, issue: int, info: dict, result: dict, contents: str) -> str:
    kind = f"A new version of `{info['id']}`: version {info['version']}" if info["version"] > 1 else \
        f"A new pack, `{info['id']}`"
    parts = [f"{kind}. Sent by {md_code(info['submitter']['name'])} in #{issue}.",
             f"How to review it: [REVIEWING.md](https://github.com/{api.repo}/blob/main/REVIEWING.md)."]
    if info["machine_translated"]:
        parts.append("The texts are machine-translated.")
    parts += _cleaned(result["cleaned"])
    stands_out = points_md(result["points"], 30_000) or "Nothing stands out. Please read it all the same."
    parts += ["## To look at", stands_out, "## The pack"]
    text = "\n\n".join(parts) + "\n\n"
    whole = f"https://github.com/{api.repo}/blob/{_branch(issue)}/packs/{info['id']}/contents.md"
    more = f"**This is only the start.** All of it is in [contents.md]({whole})."
    return text + cut_md(contents, MAX_POST - len(text), more)


def _cleaned(cleaned: list[str]) -> list[str]:
    return ["Changed by the check:", md_list([md_code(text) for text in cleaned], 5000)] if cleaned else []


def _passed(pull: dict, cleaned: list[str]) -> str:
    return "\n\n".join([
        f"Thank you! Your pack passed the check. It's now waiting for somebody to read it: {pull['html_url']}",
        *_cleaned(cleaned),
        "You can still change it: edit this issue, and it's checked again. To take it back, close the issue."])


def _refused(errors: list[str], cleaned: list[str]) -> str:
    return "\n\n".join([
        "Your pack can't be taken like this:", md_list([md_code(text) for text in errors], 40_000),
        "To fix it, edit this issue (**...** at the top right of your text, then **Edit**). It's checked again a few "
        "minutes after you save. For another share code or file, delete the old one and put the new one there. To change "
        "from one to the other, also delete the words `_No response_` where the new one goes.",
        *_cleaned(cleaned)])


def post_comment(api, issue: int, text: str, mark: str = MARK) -> None:
    """The issue's one comment with this mark: written once, then kept up to date."""
    text = f"{mark}\n{text}"
    for comment in api.get_all(f"issues/{issue}/comments"):
        if comment["user"]["id"] == BOT_ID and comment["body"].startswith(mark):
            if comment["body"] != text:
                api.send("PATCH", f"issues/comments/{comment['id']}", {"body": text})
            return
    api.send("POST", f"issues/{issue}/comments", {"body": text})


# --- withdraw ----------------------------------------------------------------------------------

def withdraw(api, issue: int) -> None:
    """The issue was closed: its pull request goes too, unless it's merged."""
    if api.get(f"issues/{issue}")["state"] != "closed":  # open again in the meantime
        return
    pulls = pulls_of(api, issue)
    if any(pull["merged_at"] for pull in pulls):
        return
    for pull in pulls:
        if pull["state"] == "open":
            api.send("PATCH", f"pulls/{pull['number']}", {"state": "closed"})
    if head_of(api, _branch(issue)):
        api.send("DELETE", f"git/refs/heads/{_branch(issue)}", None)


def main(arguments: list[str]) -> int:
    match arguments:
        case [command, issue, *more] if re.fullmatch("[0-9]{1,10}", issue):
            match command, more:
                case "read", [exe, out]:
                    read(Api(), int(issue), [exe], Path(out))
                    return 0
                case "apply", [folder]:
                    apply(Api(), int(issue), Path(folder))
                    return 0
                case "withdraw", []:
                    withdraw(Api(), int(issue))
                    return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
