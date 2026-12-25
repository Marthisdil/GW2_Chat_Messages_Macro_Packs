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
from packlib import PackError, facts, name_tree
from publish import check_origin, is_whole, retired, split_tag, website

FORMAT = 1
MAX_LIST = 4 * 1024 * 1024  # bytes; the addon reads at most 8 MB
LEFT_OUT = 3
MAPS_HOST, MAPS_PATH = "api.guildwars2.com", "/v2/maps?lang=en&ids="
MAPS_AT_ONCE = 200  # the most that the API gives
MAX_MAP_NAME = 100
_KEPT = ("id", "name", "description", "type", "language", "tags", "author", "version", "added", "updated",
         "official", "machine_translated")  # of info.json: nothing about the submitter's account
_TROUBLE = (ApiError, PackError, OSError, http.client.HTTPException, ValueError, RecursionError)


def build(api, packs: Path, commit: str, site: Path, out: Path) -> list[str]:
    """Makes the folder out, and says which published packs were left out and why."""
    api = Once(api)
    releases = api.get_all("releases")
    known, map_names = _present(api)
    listed, problems = {}, []
    for info, data in _packs(packs):
        assets = _files_of(releases, info)
        if not assets:
            continue  # not published (yet): that's publishing's to report
        try:
            _check(api, packs, commit, info, data, assets, known)
        except PackError as error:
            problems.append(f"{info['id']}: {error}")
        else:
            listed[info["id"]] = (info, data)
    _write(listed, _downloads(releases), map_names, site, out)
    return problems


def build_local(packs: Path, site: Path, out: Path) -> None:
    _write({info["id"]: (info, data) for info, data in _packs(packs)}, {}, {}, site, out)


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
    if any((asset["digest"], asset["size"]) != (f"sha256:{digest}", len(data)) for asset in assets):
        raise PackError("The file in its release isn't the one on main.")
    if known.get(info["id"]) != {**{field: info[field] for field in _KEPT}, "sha256": digest}:
        check_origin(api, packs / info["id"], info, commit)


def _present(api) -> tuple[dict[str, dict], dict[int, str]]:
    """What the website says of each pack now, {id: fields}, and its map names.

    It's deployed from main only, so what it says was checked here before. When it doesn't answer, the run
    fails: to check all again could leave packs out, as an old approval may not count any more (a helper left).
    """
    address = urlsplit(website(api))
    try:
        data = fetch(address.netloc, address.path + "packs.json", MAX_LIST)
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
    return {**{field: info[field] for field in _KEPT}, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            **facts(pack), "tree": name_tree(pack)}


def _write(listed: dict, downloads: dict[str, int], old_names: dict[int, str], site: Path, out: Path) -> None:
    entries = [_entry(info, data) for info, data in listed.values()]
    names = _map_names(sorted({map_id for entry in entries for map_id in entry["map_ids"]}), old_names)
    for entry in entries:
        entry["maps"] = [{"id": map_id, "name": names[map_id]} for map_id in entry.pop("map_ids")]
    head = {"format": FORMAT, "updated": _now()}
    files = {"packs.json": _compact({**head, "packs": entries}),
             "ratings.json": _compact({**head, "packs": {pack_id: {"downloads": downloads.get(pack_id, 0)}
                                                         for pack_id in listed}})}
    for name, data in files.items():
        if len(data) > MAX_LIST:
            raise RuntimeError(f"{name} is too big: {len(data)} bytes, at most {MAX_LIST}")
    if out.exists():
        shutil.rmtree(out)
    if site.is_dir():  # there's no website yet
        shutil.copytree(site, out)
    (out / "packs").mkdir(parents=True)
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
