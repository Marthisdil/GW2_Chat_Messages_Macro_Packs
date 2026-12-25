# SPDX-License-Identifier: LGPL-3.0-only
"""What happens to a pack somebody sent with the form.

    py scripts/submission.py read <issue> <PackCheck.exe> <out folder>

read has no right to write anything on GitHub. It reads the issue and its file, checks them, and leaves
what it found in the out folder for the job that answers.
"""
import json
import sys
from pathlib import Path

from check_packs import load_pin, run_check
from contents import points
from forms import share_fields
from github_api import Api, download
from packlib import PackError, dump, name_tree

MAX_FILE = 1024 * 1024
MAX_NAMES = 32 * 1024  # of a pack in packs.json
LABEL = "pack"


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
        data = download(fields.pop("file_url"), MAX_FILE)
        result["fields"] = fields
        checked, pack = run_check(command, data, fields["name"], load_pin()["max_format"])
        result.update(errors=checked["errors"], cleaned=checked["cleaned"])
        if pack is not None:
            result["points"] = _look_at(json.loads(pack), checked["points"])
    except PackError as error:
        result["errors"], pack = [str(error)], None
    result["ok"] = pack is not None
    if pack is not None:
        (out / "pack.json").write_bytes(pack)
    (out / "result.json").write_bytes(dump(result))


def _open_submission(api, issue: int) -> dict:
    found = api.get(f"issues/{issue}")
    if "pull_request" in found or found["state"] != "open" or LABEL not in [label["name"] for label in found["labels"]]:
        raise RuntimeError(f"Issue {issue} isn't an open one with the label {LABEL}")
    return found


def _look_at(pack: dict, checked: list[dict]) -> list[dict]:
    names = len(json.dumps(name_tree(pack), ensure_ascii=False, separators=(",", ":")).encode())
    if names > MAX_NAMES:
        raise PackError(f"The names of its folders, chains and macros are too long for the list: {names // 1024 + 1} KB "
                        f"together, at most {MAX_NAMES // 1024} KB. Use shorter names or fewer macros.")
    return points(pack, checked)


def main(arguments: list[str]) -> int:
    match arguments:
        case ["read", issue, exe, out] if issue.isascii() and issue.isdigit():
            read(Api(), int(issue), [exe], Path(out))
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
