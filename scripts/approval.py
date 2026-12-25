# SPDX-License-Identifier: LGPL-3.0-only
"""Who approved a pull request, and whether that counts.

    py scripts/approval.py status <pull request>

The owner's approval counts, and so does that of a helper (somebody with write access) for a pack that
isn't their own. A bot's never does. status shows the answer on the pull request as reviewer-check;
publishing asks again, because a helper's own workflow could post that too.
"""
import re
import sys
from urllib.parse import quote

from github_api import Api, ApiError
from packlib import OWNER_ID
from submission import REVIEW, set_status

_SUBMISSION = re.compile(r"submission-([1-9][0-9]{0,9})")


def approved(api, number: int) -> tuple[bool, str]:
    """Whether the pull request may be published as it is now, and why."""
    return _approved(api, api.get(f"pulls/{number}"))


def post_status(api, number: int) -> None:
    """Shows it on the commit that was looked at, so a commit that comes just then gets nothing."""
    pull = api.get(f"pulls/{number}")
    head = pull["head"]["sha"]
    good, why = _approved(api, pull)
    state = "success" if good else "pending"
    states = {one["context"]: one["state"] for one in api.get(f"commits/{head}/status")["statuses"]}
    if states.get(REVIEW) != state:
        set_status(api, head, REVIEW, state, why)


def submission_of(pull: dict) -> int | None:
    """The issue that a pull request was made from, by the name of its branch."""
    branch = _SUBMISSION.fullmatch(pull["head"]["ref"])
    return int(branch[1]) if branch else None


def _approved(api, pull: dict) -> tuple[bool, str]:
    if pull["base"]["ref"] != "main" or (pull["head"]["repo"] or {}).get("full_name") != api.repo:
        return False, "Not a pull request from this repository into main"
    if _id(pull["user"]) == OWNER_ID == _id(pull["merged_by"]):
        return True, "Opened and merged by the owner"  # GitHub lets nobody approve their own
    why = "Waiting for an approval"
    for review in _newest(api.get_all(f"pulls/{pull['number']}/reviews")):
        if review["state"] != "APPROVED":
            continue
        refused = _refused(api, pull, review)
        if not refused:
            return True, "Approved"
        why = refused
    return False, why


def _newest(reviews: list[dict]) -> list[dict]:
    """Everybody's newest review, in GitHub's order, oldest first. A comment doesn't change an earlier one."""
    newest = {}
    for review in reviews:
        if review["user"] and review["state"] not in ("COMMENTED", "PENDING"):
            newest[review["user"]["id"]] = review
    return list(newest.values())


def _refused(api, pull: dict, review: dict) -> str:
    """Why an approval doesn't count, or nothing."""
    user = review["user"]
    if user["type"] != "User":
        return "A bot's approval doesn't count"
    if review["commit_id"] != pull["head"]["sha"]:
        return "It was changed after the approval. Waiting for a new one"
    if user["id"] == OWNER_ID:
        return ""
    if not _may_write(api, user):
        return "Waiting for an approval by the owner or a helper"
    senders = _senders(api, pull)
    if not senders:
        return "Nobody knows who sent it, so only the owner can approve it"
    return "Nobody can approve their own pack" if user["id"] in senders else ""


def _may_write(api, user: dict) -> bool:
    try:
        found = api.get(f"collaborators/{quote(user['login'], safe='')}/permission")
    except ApiError as error:
        if error.status != 404:
            raise
        return False
    return found["permission"] in ("admin", "write") and _id(found["user"]) == user["id"]


def _senders(api, pull: dict) -> set[int]:
    """Whose pack it is: the author of the form's issue, and whoever opened the pull request, if not a bot."""
    people = [pull["user"]]
    number = submission_of(pull)
    if number:
        try:
            issue = api.get(f"issues/{number}")
        except ApiError as error:
            if error.status not in (404, 410):
                raise
        else:
            if "pull_request" not in issue:
                people.append(issue["user"])
    return {user["id"] for user in people if user and user["type"] != "Bot"}


def _id(user: dict | None) -> int | None:
    return user["id"] if user else None


def main(arguments: list[str]) -> int:
    match arguments:
        case ["status", number] if re.fullmatch("[0-9]{1,10}", number):
            post_status(Api(), int(number))
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
