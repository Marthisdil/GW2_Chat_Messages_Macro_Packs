# SPDX-License-Identifier: LGPL-3.0-only
"""Publishes the approved packs on main: each version is a release with the file <id>.json.

    py scripts/publish.py plan
    py scripts/publish.py verify <commit> <PackCheck.exe> <result file>
    py scripts/publish.py release <commit> [<verify's result file>]

plan says whether there's something to verify. verify may write nothing: it checks every new version
again, as if nothing had been checked before it was merged. release makes the releases, answers the
submitters, reports what was refused, and deletes the releases of packs that were taken down. All three
look at packs/ as it's checked out here, which has to be the commit. A run that stops half way is
finished by the next one.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from approval import approved, submission_of
from check_packs import NOT_MADE, ROOT, for_log, is_made, load_pin, read_info, run_check
from contents import contents_md, md_code
from github_api import Api, ApiError, Once
from packlib import LANGUAGES, TYPES, PackError, valid_id
from submission import BOT_ID, LABEL, folder_entries, post_comment, pulls_of, read_json

FILES = {"pack.json", "info.json", "contents.md"}
PROBLEM = "publishing-problem"  # the label
PUBLISHED = "<!-- published -->"
NOTHING = {"good": [], "refused": []}
MAX_WHY = 2000  # characters
SECONDS = 120  # for one run of gh
_TAG = re.compile(r"(.+)-v([1-9][0-9]{0,8})")
_INFO = re.compile(r"packs/([^/]+)/info\.json")
_GH = ["gh"]


def website(api, pack_id: str = "") -> str:
    owner, name = api.repo.split("/")
    return f"https://{owner.lower()}.github.io/{name}/" + (f"#pack={pack_id}" if pack_id else "")


# --- What's there ------------------------------------------------------------------------------

def versions_of(releases: list[dict]) -> dict[str, set[int]]:
    """The published versions of each pack. A draft, or a release without its file, isn't one."""
    found = {}
    for release in releases:
        pack_id, version = split_tag(release["tag_name"])
        if pack_id and is_whole(release, pack_id):
            found.setdefault(pack_id, set()).add(version)
    return found


def split_tag(tag: str) -> tuple[str, int]:
    match = _TAG.fullmatch(tag)
    return (match[1], int(match[2])) if match and valid_id(match[1]) else ("", 0)


def is_whole(release: dict, pack_id: str) -> bool:
    return not release["draft"] and any(asset["name"] == f"{pack_id}.json" and asset["state"] == "uploaded"
                                        for asset in release["assets"])


def retired(packs: Path) -> set[str]:
    return set(json.loads((packs / "retired.json").read_bytes()))


# --- plan --------------------------------------------------------------------------------------

def waiting(api, packs: Path) -> list[str]:
    """The folders whose version isn't published, and those that nobody can tell it of."""
    return _waiting(packs, versions_of(api.get_all("releases")))


def _waiting(packs: Path, versions: dict[str, set[int]]) -> list[str]:
    found = []
    for folder in sorted(path for path in packs.iterdir() if path.is_dir()):
        try:
            if read_info(folder)["version"] in versions.get(folder.name, ()):
                continue
        except PackError:
            pass  # verify says what's wrong
        found.append(folder.name)
    return found


# --- verify ------------------------------------------------------------------------------------

def verify(api, packs: Path, commit: str, command: list[str]) -> dict:
    """{"good": [{id, version}], "refused": [{folder, version, why}]}. command starts PackCheck.

    Only what's wrong with a pack refuses it. When GitHub or PackCheck has a problem, the run fails.
    """
    api = Once(api)
    versions, result = versions_of(api.get_all("releases")), {"good": [], "refused": []}
    for name in _waiting(packs, versions):
        version = None
        try:
            info = read_info(packs / name)
            version = info["version"]
            _check_version(info, versions.get(name, set()), retired(packs))
            _check_files(packs / name, info, command)
            check_origin(api, packs / name, info, commit)
        except PackError as error:
            result["refused"].append({"folder": name, "version": version, "why": str(error)[:MAX_WHY]})
        else:
            result["good"].append({"id": name, "version": version})
    return result


def _check_version(info: dict, published: set[int], retired: set[str]) -> None:
    if info["id"] in retired:
        raise PackError("This pack was taken down: its id is in packs/retired.json.")
    newest = max(published, default=0)
    if info["version"] <= newest:  # not "newest + 1": of two quick merges GitHub may leave the first one's run out
        raise PackError(f"info.json has version {info['version']}, but version {newest} is published already.")


def _check_files(folder: Path, info: dict, command: list[str]) -> None:
    if {path.name for path in folder.iterdir()} != FILES:
        raise PackError("The folder doesn't have exactly the files pack.json, info.json and contents.md.")
    data = (folder / "pack.json").read_bytes()
    result, made = run_check(command, data, info["name"], load_pin()["max_format"])
    if made is None:
        raise PackError("PackCheck refuses it: " + " ".join(result["errors"]))
    if not is_made(data, made, info):
        raise PackError(NOT_MADE + ".")
    if contents_md(info, json.loads(data)).encode() != (folder / "contents.md").read_bytes():
        raise PackError("contents.md doesn't say what's in the pack.")


def check_origin(api, folder: Path, info: dict, commit: str) -> None:
    """The pack came with an approved pull request, and is still what was approved."""
    newest = api.get("commits", path=f"packs/{folder.name}", sha=commit, per_page=1)
    pulls = [pull for one in newest for pull in api.get_all(f"commits/{one['sha']}/pulls")
             if pull["merged_at"] and pull["base"]["ref"] == "main"]
    if not pulls:
        raise PackError("It didn't come with a merged pull request.")
    here = {path.name: _git_name(path.read_bytes()) for path in folder.iterdir()}
    for pull in pulls:
        where = f"Pull request {pull['number']}"
        good, why = approved(api, pull["number"])
        if not good:
            raise PackError(f"{where} has no approval that counts: {why}.")
        # Needed because the order of commits comes from dates that anybody can make up.
        if _files_at(api, pull["head"]["sha"], folder.name) != here:
            raise PackError(f"{where} was approved with other files than the ones on main.")
        issue = submission_of(pull)
        if issue and _author(api, issue) != info["submitter"]["id"]:
            raise PackError(f"The submitter in info.json isn't who wrote the issue {issue}.")


def _git_name(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _files_at(api, commit: str, pack_id: str) -> dict[str, str]:
    """The files of a pack in a commit: {name: git's name for it}."""
    entries = folder_entries(api, api.get(f"git/commits/{commit}")["tree"]["sha"])
    for name in ("packs", pack_id):
        if name not in entries:
            return {}
        entries = folder_entries(api, entries[name])
    return entries


def _author(api, issue: int) -> int | None:
    try:
        user = api.get(f"issues/{issue}")["user"]
    except ApiError as error:
        if error.status not in (404, 410):
            raise
        return None
    return user["id"] if user else None


# --- release -----------------------------------------------------------------------------------

def release(api, packs: Path, commit: str, result: dict) -> None:
    """Takes only ids and versions from the result. Everything else is read from main again."""
    _check_result(packs, result)
    releases = api.get_all("releases")  # with the drafts, which only this job can see
    for pack_id in sorted(retired(packs)):
        for tag in sorted({one["tag_name"] for one in releases if split_tag(one["tag_name"])[0] == pack_id}):
            _delete(api, tag, releases)
    if result["refused"]:
        _report(api, result["refused"])
    versions, failed = versions_of(releases), []
    for one in result["good"]:
        if one["version"] in versions.get(one["id"], ()):
            continue
        try:
            _publish(api, packs / one["id"], commit, releases)
        except (ApiError, RuntimeError) as error:
            failed.append(f"{one['id']}: {error}")
        else:
            versions.setdefault(one["id"], set()).add(one["version"])
    _answer(api, versions)
    if failed:
        raise RuntimeError("Not published: " + "; ".join(failed))


def _check_result(packs: Path, result: dict) -> None:
    if not (isinstance(result, dict) and set(result) == set(NOTHING)
            and all(isinstance(result[key], list) for key in result)
            and all(_is_on_main(packs, one) for one in result["good"])
            and all(_is_refusal(one) for one in result["refused"])):
        raise RuntimeError("What verify left isn't a result of it")


def _is_refusal(one) -> bool:
    return (isinstance(one, dict) and set(one) == {"folder", "version", "why"} and isinstance(one["folder"], str)
            and isinstance(one["why"], str) and len(one["why"]) <= MAX_WHY
            and (one["version"] is None or type(one["version"]) is int))


def _is_on_main(packs: Path, one) -> bool:
    if not isinstance(one, dict) or set(one) != {"id", "version"} or not valid_id(one["id"]):
        return False
    try:
        return type(one["version"]) is int and read_info(packs / one["id"])["version"] == one["version"]
    except PackError:
        return False


def _delete(api, tag: str, releases: list[dict]) -> None:
    """The tag goes first: a release without one is still found by the next run, a tag alone isn't."""
    try:
        api.send("DELETE", f"git/refs/tags/{tag}", None)
    except ApiError as error:
        if error.status not in (404, 422):  # there's none
            raise
    for one in releases:
        if one["tag_name"] == tag:
            api.send("DELETE", f"releases/{one['id']}", None)


def _publish(api, folder: Path, commit: str, releases: list[dict]) -> None:
    info = read_info(folder)
    tag = f"{info['id']}-v{info['version']}"
    if any(one["tag_name"] == tag for one in releases):  # a run stopped half way, or its file was deleted
        _delete(api, tag, releases)
    with tempfile.TemporaryDirectory() as temp:
        file, notes = Path(temp) / f"{info['id']}.json", Path(temp) / "notes.md"
        file.write_bytes((folder / "pack.json").read_bytes())
        notes.write_text(_notes(api, info), encoding="utf-8")
        _gh("release", "create", tag, str(file), f"--repo={api.repo}", f"--target={commit}", "--latest=false",
            f"--title={info['name']} (version {info['version']})", f"--notes-file={notes}")


def _notes(api, info: dict) -> str:
    parts = [md_code(info["description"]),
             f"By {md_code(info['author'])}. {TYPES[info['type']]}, {LANGUAGES[info['language']]}."]
    if info["machine_translated"]:
        parts.append("The texts are machine-translated.")
    parts += [f"Download `{info['id']}.json` below and import it in the library window of Chat Messages. "
              f"[The website]({website(api, info['id'])}) shows every message in it.",
              "Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)."]
    return "\n\n".join(parts) + "\n"


def _gh(*arguments: str) -> None:
    run = subprocess.run([*_GH, *arguments], capture_output=True, timeout=SECONDS, encoding="utf-8", errors="replace")
    if run.returncode:
        raise RuntimeError(f"gh failed ({run.returncode}): {for_log(run.stderr)}")


def _answer(api, versions: dict[str, set[int]]) -> None:
    """Every open submission whose version is published gets the link and is closed.

    Not only those of this run: an earlier one may have stopped before it came to this.
    """
    for issue in api.get_all("issues", state="open", labels=LABEL):
        if "pull_request" in issue:
            continue
        for pull in pulls_of(api, issue["number"]):
            if not pull["merged_at"]:
                continue
            pack_id, version = _brought(api, pull)
            if pack_id and version <= max(versions.get(pack_id, ()), default=0):  # or a newer one is
                text = (f"Your pack is published, thank you! In a few minutes it's here: {website(api, pack_id)}\n\n"
                        f"Its id is `{pack_id}`. To send a new version, use the form again and fill in that id.")
                post_comment(api, issue["number"], text, PUBLISHED)
                api.send("PATCH", f"issues/{issue['number']}", {"state": "closed", "state_reason": "completed"})
                break


def _brought(api, pull: dict) -> tuple[str, int]:
    """The id and the version that a pull request of the check brought."""
    files = [_INFO.fullmatch(file["filename"]) for file in api.get_all(f"pulls/{pull['number']}/files")]
    ids = [match[1] for match in files if match and valid_id(match[1])]
    if len(ids) != 1:
        return "", 0
    info = _files_at(api, pull["head"]["sha"], ids[0]).get("info.json")
    return (ids[0], read_json(api, info)["version"]) if info else ("", 0)


def _report(api, refused: list[dict]) -> None:
    """One issue for the owner about each refused version, never a second one."""
    # Anybody can write an issue with such a title, so only the bot's count.
    there = {issue["title"] for issue in api.get_all("issues", state="all", labels=PROBLEM)
             if issue["user"] and issue["user"]["id"] == BOT_ID}
    owner = api.repo.split("/")[0]
    for one in refused:
        folder = one["folder"] if valid_id(one["folder"]) else md_code(one["folder"][:25])
        title = f"[PUBLISHING] {folder} v{one['version'] or '?'}"
        if title in there:
            continue
        api.send("POST", "issues", {"title": title, "labels": [PROBLEM], "body": (
            f"@{owner}, this pack is on `main`, but I didn't publish it:\n\n{md_code(one['why'])}\n\n"
            "It's checked again once a day, and published as soon as nothing is wrong any more. To do it at once: "
            "**Actions > Publish > Run workflow**. Is only the approval missing? You can still approve the merged "
            "pull request. You get no second issue about this version, even if you close this one.")})


def main(arguments: list[str]) -> int:
    packs = ROOT / "packs"
    match arguments:
        case ["plan"]:
            found = waiting(Api(), packs)
            for name in found:
                print("To verify: " + for_log(name))
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"verify={'true' if found else 'false'}\n")
            return 0
        case ["verify", commit, exe, out]:
            result = verify(Api(), packs, commit, [exe])
            Path(out).write_text(json.dumps(result), encoding="utf-8")
            for one in result["refused"]:
                print(f"Refused: {for_log(one['folder'])} {for_log(one['why'])}")
            print(f"{len(result['good'])} to publish, {len(result['refused'])} refused")
            return 0
        case ["release", commit, *file] if len(file) < 2:
            release(Api(), packs, commit, json.loads(Path(file[0]).read_bytes()) if file else NOTHING)
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
