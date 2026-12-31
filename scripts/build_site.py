# SPDX-License-Identifier: LGPL-3.0-only
"""Makes the website's folder _site: the files of site/, packs.json, ratings.json, and every listed pack.

    py scripts/build_site.py <commit>
    py scripts/build_site.py --local <packs folder>

The commit is the one that's checked out here. --local is for looking at the website on this PC: it
lists every pack of the folder, without asking GitHub.

Exit code: 0 = all fine, 3 = made, but a published pack was left out (the log says why).
"""
import hashlib
import http.client
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from check_packs import ROOT, for_log, read_info
from github_api import Api, ApiError, Once, fetch
from packlib import MAX_FILE, PackError, facts, name_tree, nodes
from publish import check_origin, is_whole, retired, split_tag, website
from ratings import LABEL, count

FORMAT = 1
MAX_LIST = 4 * 1024 * 1024  # bytes; the addon reads at most 8 MB
LEFT_OUT = 3
MAPS_HOST, MAPS_PATH = "api.guildwars2.com", "/v2/maps?lang=en&ids="
MAPS_AT_ONCE = 200  # the most that the API gives
MAX_MAP_NAME = 100
SCHEDULED_SINCE = "2026.12.26.0130"  # the addon's first release that reads scheduled macros (export format 3)
SOUNDS_SINCE = "2026.12.28.2303"  # and the first that reads their sounds: an older one goes by its settings
_KEPT = ("id", "name", "description", "type", "language", "tags", "author", "version", "added", "updated",
         "official", "machine_translated")  # of info.json: nothing about the submitter's account
_TROUBLE = (ApiError, PackError, OSError, http.client.HTTPException, ValueError, RecursionError)


def build(api, packs: Path, commit: str, site: Path, out: Path) -> list[str]:
    """Makes the folder out, and says which published packs were left out and why."""
    api = Once(api)
    releases = api.get_all("releases")
    known, map_names = _present(api)
    listed, problems = {}, []
    on_main = _packs(packs)
    for info, data in on_main:
        assets = _files_of(releases, info)
        try:
            if assets:
                _check(api, packs, commit, info, data, assets, known)
                listed[info["id"]] = (info, data)
            elif earlier := _earlier(api, releases, known.get(info["id"])):  # why is publishing's to report
                listed[info["id"]] = earlier
                print(for_log(f"{info['id']}: version {info['version']} has no release, so an earlier one stays"))
        except PackError as error:
            problems.append(f"{info['id']}: {error}")
    votes = count(api.get_all("issues", labels=LABEL, state="all"),
                  {info["id"]: info for info, _ in on_main if info["id"] in listed})
    downloads = _downloads(releases)
    numbers = {pack_id: {"downloads": downloads.get(pack_id, 0), **votes.get(pack_id, {})} for pack_id in listed}
    _write(listed, numbers, map_names, site, out)
    return problems


def build_local(packs: Path, site: Path, out: Path) -> None:
    listed = {info["id"]: (info, data) for info, data in _packs(packs)}
    _write(listed, {pack_id: {"downloads": 0} for pack_id in listed}, {}, site, out)


def _packs(packs: Path) -> list[tuple[dict, bytes]]:
    """The packs on main whose info.json is right, with their files, sorted by id."""
    found, gone = [], retired(packs) if (packs / "retired.json").is_file() else set()
    for folder in packs.iterdir():
        if folder.is_dir() and folder.name not in gone:
            try:
                found.append((read_info(folder), (folder / "pack.json").read_bytes()))
            except PackError as error:
                print(for_log(f"{folder.name}: {error}"))
    return sorted(found, key=lambda pack: pack[0]["id"])


# --- What may be listed ------------------------------------------------------------------------

def _files_of(releases: list[dict], info: dict) -> list[dict]:
    """The pack's file in the release of its version, if it's published."""
    tag, name = f"{info['id']}-v{info['version']}", f"{info['id']}.json"
    return [asset for release in releases if release["tag_name"] == tag and is_whole(release, info["id"])
            for asset in release["assets"] if asset["name"] == name]


def _check(api, packs: Path, commit: str, info: dict, data: bytes, assets: list[dict], known: dict) -> None:
    """A helper can change releases, and make one by hand: a release alone doesn't mean that a pack was approved."""
    digest = hashlib.sha256(data).hexdigest()
    if not _is_in(assets, data):
        raise PackError("The file in its release isn't the one on main.")
    if known.get(info["id"]) != {**{field: info[field] for field in _KEPT}, "sha256": digest}:
        check_origin(api, packs / info["id"], info, commit)


def _earlier(api, releases: list[dict], now: dict | None) -> tuple[dict, bytes] | None:
    """What the website lists of a pack now, if that's still published: it stays until the version on main is.

    It was checked before it was listed. When the website's file isn't the listed one, the run fails: the
    list and the file can come from two versions of the website for some minutes.
    """
    assets = _files_of(releases, now) if now else []
    if not assets:
        return None
    try:
        data = _from_website(api, f"packs/{now['id']}.json", MAX_FILE)
    except PackError:
        data = b""  # too big, so it isn't the listed one either
    if hashlib.sha256(data).hexdigest() != now["sha256"]:
        raise RuntimeError(f"The website's file of {now['id']} isn't the one in its list")
    if not _is_in(assets, data):
        raise PackError("The file in the release of its earlier version isn't the one on the website.")
    return now, data


def _is_in(assets: list[dict], data: bytes) -> bool:
    expected = (f"sha256:{hashlib.sha256(data).hexdigest()}", len(data))
    return all((asset["digest"], asset["size"]) == expected for asset in assets)


def _present(api) -> tuple[dict[str, dict], dict[int, str]]:
    """What the website says of each pack now, {id: fields}, and its map names.

    It's deployed from main only, so what it says was checked here before. When it doesn't answer, the run
    fails: to check all again could leave packs out, as an old approval may not count any more (a helper left).
    """
    try:
        data = _from_website(api, "packs.json", MAX_LIST)
    except ApiError as error:
        if error.status != 404:
            raise
        return {}, {}  # the first time
    try:
        packs = json.loads(data)["packs"]
        return ({pack["id"]: {field: pack[field] for field in (*_KEPT, "sha256")} for pack in packs},
                _names_in([one for pack in packs for one in pack["maps"]]))
    except (ValueError, RecursionError, KeyError, TypeError) as error:
        print(for_log(f"The present list makes no sense: {error!r}"))
        return {}, {}


def _from_website(api, name: str, limit: int) -> bytes:
    address = urlsplit(website(api))
    return fetch(address.netloc, address.path + name, limit)


# --- What the lists say ------------------------------------------------------------------------

def _downloads(releases: list[dict]) -> dict[str, int]:
    """Of each pack, all versions together."""
    count = {}
    for release in releases:
        pack_id, _ = split_tag(release["tag_name"])
        for asset in release["assets"]:
            if pack_id and asset["name"] == f"{pack_id}.json":
                count[pack_id] = count.get(pack_id, 0) + asset["download_count"]
    return count


def _names_in(maps) -> dict[int, str]:
    """{id: name} of a list of maps. Raises TypeError or KeyError when it isn't one."""
    return {one["id"]: one["name"] for one in maps if type(one["id"]) is int and isinstance(one["name"], str)
            and 0 < len(one["name"]) <= MAX_MAP_NAME}


def _map_names(ids: list[int], old: dict[int, str]) -> dict[int, str]:
    """From the game's API. What it doesn't say keeps the name the website has, or gets none."""
    found = {}
    for start in range(0, len(ids), MAPS_AT_ONCE):
        part = ",".join(map(str, ids[start:start + MAPS_AT_ONCE]))
        try:
            found.update(_names_in(json.loads(fetch(MAPS_HOST, MAPS_PATH + part, MAX_LIST))))
        except (*_TROUBLE, KeyError, TypeError) as error:
            print(for_log(f"No map names: {error!r}"))
    return {map_id: found.get(map_id) or old.get(map_id, "") for map_id in ids}


def _entry(info: dict, data: bytes) -> dict:
    pack = json.loads(data)
    tree = name_tree(pack)  # without the sections that hold nothing
    needs = {"min_addon": SCHEDULED_SINCE} if "scheduled" in tree else {}
    if any("sound" in node.get("schedule", {}) for node in nodes(pack)):
        needs = {"min_addon": SOUNDS_SINCE}
    return {**{field: info[field] for field in _KEPT}, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            **facts(pack), **needs, "tree": tree}


def _write(listed: dict, numbers: dict[str, dict], old_names: dict[int, str], site: Path, out: Path) -> None:
    entries = [_entry(info, data) for info, data in listed.values()]
    names = _map_names(sorted({map_id for entry in entries for map_id in entry["map_ids"]}), old_names)
    for entry in entries:
        entry["maps"] = [{"id": map_id, "name": names[map_id]} for map_id in entry.pop("map_ids")]
    head = {"format": FORMAT, "updated": _now()}
    files = {"packs.json": _compact({**head, "packs": entries}),
             "ratings.json": _compact({**head, "packs": numbers})}
    for name, data in files.items():
        if len(data) > MAX_LIST:
            raise RuntimeError(f"{name} is too big: {len(data)} bytes, at most {MAX_LIST}")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(site, out)
    (out / "packs").mkdir()
    for pack_id, (_, data) in listed.items():
        files[f"packs/{pack_id}.json"] = data
    for name, data in files.items():
        (out / name).write_bytes(data)


def _compact(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(arguments: list[str]) -> int:
    site, out = ROOT / "site", ROOT / "_site"
    match arguments:
        case ["--local", packs]:
            build_local(Path(packs), site, out)
            return 0
        case [commit]:
            problems = build(Api(), ROOT / "packs", commit, site, out)
            for problem in problems:
                print("Left out: " + for_log(problem))
            return LEFT_OUT if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
