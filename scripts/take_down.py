# SPDX-License-Identifier: LGPL-3.0-only
"""Opens the pull request that takes a pack down.

    py scripts/take_down.py <id>

It deletes packs/<id>/ and puts the id into packs/retired.json. Once it's merged, publishing deletes the
pack's releases and makes the list without it. Started again, it makes the pull request again on main as
it is by then. Exit code: 1 = there's no such pack (the log says so).
"""
import sys
from datetime import UTC, datetime

from github_api import Api
from packlib import PackError, dump, valid_id
from submission import CHECK, REVIEW, Main, commit_on_main, head_of, pulls_from, set_status


def take_down(api, pack_id: str) -> str:
    """The address of the pull request. No PackError repeats an id that isn't a valid one."""
    if not valid_id(pack_id):
        raise PackError("That isn't a pack's id. The website shows the id with the pack.")
    main = Main(api)
    if pack_id not in main.ids:
        raise PackError(f"The pack {pack_id} was taken down already." if pack_id in main.retired else
                        f"There's no pack with the id {pack_id}. The website shows the id with the pack.")
    branch, title = f"take-down-{pack_id}", f"Take down {pack_id}"
    head = commit_on_main(api, main, branch, head_of(api, branch) is not None, _tree(api, main, pack_id), title)
    pull = next((pull for pull in pulls_from(api, branch) if pull["state"] == "open"), None)
    if pull is None:
        pull = api.send("POST", "pulls", {"head": branch, "base": "main", "title": title, "body": _text(pack_id)})
    set_status(api, head, CHECK, "success", "Nothing to check: the pack goes away")
    set_status(api, head, REVIEW, "pending", "Waiting for the owner's approval")
    return pull["html_url"]


def _tree(api, main: Main, pack_id: str) -> str:
    """main's files without the pack, and with its id in retired.json."""
    found = api.get(f"git/trees/{main.folder(pack_id)}", recursive=1)
    if found["truncated"]:
        raise RuntimeError("GitHub didn't list the whole folder")
    file = {"mode": "100644", "type": "blob"}
    retired = {pack_id: _now().strftime("%Y-%m-%d"), **main.retired}
    entries = [{"path": f"packs/{pack_id}/{entry['path']}", **file, "sha": None}  # None deletes it
               for entry in found["tree"] if entry["type"] != "tree"]
    entries.append({"path": "packs/retired.json", **file, "content": dump(retired).decode()})
    return api.send("POST", "git/trees", {"base_tree": main.tree, "tree": entries})["sha"]


def _text(pack_id: str) -> str:
    return (f"This takes the pack `{pack_id}` down: it deletes its folder and puts its id into `packs/retired.json`.\n\n"
            "**Merging it is final.** Publishing then deletes all its releases and takes it off the website, and its id "
            "is never used again. Copies that players already imported stay with them.\n\n"
            "Only the owner can approve this. To keep the pack, close this pull request.")


def _now() -> datetime:  # replaced in the tests
    return datetime.now(UTC)


def main(arguments: list[str]) -> int:
    match arguments:
        case [pack_id]:
            try:
                print("Approve and merge it here: " + take_down(Api(), pack_id))
            except PackError as error:
                print(f"::error::{error}")
                return 1
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
