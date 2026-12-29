# SPDX-License-Identifier: LGPL-3.0-only
"""The ratings players send with the form "Rate a pack". The issues are the only record: every time the website is made,
scripts/build_site.py counts all of them again with count.

    py scripts/ratings.py answer <issue>

answer says on one rating whether it counts, closes it, and starts the workflow that makes the website. What the
player wrote is never repeated.
"""
import re
import sys
from pathlib import Path

from check_packs import ROOT, for_log, read_info
from forms import parse
from github_api import Api
from packlib import PackError, valid_id
from submission import BOT_ID, post_comment

# .github/ISSUE_TEMPLATE/rate-a-pack.yml has the same ids and labels. The addon fills in "pack" and "rating" by them.
RATE = {"pack": "Pack", "rating": "Rating", "comment": "Comment"}
LABEL = "rating"  # the form sets it. Without it an issue isn't a rating, so taking it off takes the vote out
MAX_LABEL = 50  # characters, GitHub's limit
MARK = "<!-- rating -->"
GHOST_ID = 10137  # GitHub shows every deleted account as this one, so their votes can't be told apart
START_VOTES = 5  # the score is as if a pack had this many average votes more, so a single 5 isn't the best


def read_rating(body: str) -> tuple[str, int, bool]:
    """The pack's id, the stars, and whether there's a comment. A PackError is for the player."""
    values = parse(body, list(RATE.values()), "Rate a pack")
    pack_id, rating = values[RATE["pack"]].lower(), values[RATE["rating"]]
    if not valid_id(pack_id):
        raise PackError(f"\"{RATE['pack']}\" must be the pack's id, like end-of-dragons. The website shows it with the "
                        "pack.")
    if not re.fullmatch("[1-5]", rating):
        raise PackError(f"\"{RATE['rating']}\" must be a whole number from 1 to 5. 5 is the best.")
    return pack_id, int(rating), values[RATE["comment"]] != ""


def count(issues: list[dict], packs: dict[str, dict]) -> dict[str, dict]:
    """What ratings.json says of each pack with a vote. packs: {id: info.json}. Of each account the newest one counts."""
    votes = {}  # {pack: {account: (stars, has a comment)}}
    for issue in sorted(issues, key=lambda issue: issue["number"]):
        account = issue["user"]
        if not _is_rating(issue) or not account or account["id"] == GHOST_ID or account["type"] == "Bot":
            continue
        try:
            pack_id, stars, comment = _vote(issue, packs)
        except PackError:
            continue
        votes.setdefault(pack_id, {})[account["id"]] = (stars, comment)
    every = [stars for given in votes.values() for stars, _ in given.values()]
    found = {}
    for pack_id, given in votes.items():
        total = sum(stars for stars, _ in given.values())
        score = (total + START_VOTES * sum(every) / len(every)) / (len(given) + START_VOTES)
        found[pack_id] = {"votes": len(given), "average": round(total / len(given), 1), "score": round(score, 3),
                          "comments": sum(comment for _, comment in given.values())}
    return found


def _is_rating(issue: dict) -> bool:
    return "pull_request" not in issue and LABEL in [label["name"] for label in issue["labels"]]


def _vote(issue: dict, packs: dict[str, dict]) -> tuple[str, int, bool]:
    pack_id, stars, comment = read_rating(issue["body"])
    if pack_id not in packs:
        raise PackError("There's no pack with this id. The website shows the id with the pack.")
    if issue["user"] and issue["user"]["id"] == packs[pack_id]["submitter"]["id"]:
        raise PackError("You shared this pack, so your own rating doesn't count.")
    return pack_id, stars, comment


def answer(api, issue: int, packs: dict[str, dict]) -> None:
    """Closes a rating with its title and labels, or with a comment that says why it doesn't count."""
    found = api.get(f"issues/{issue}")
    if not _is_rating(found):  # the owner took it out in the meantime
        return
    labels, change = [LABEL], {"state": "closed"}
    try:
        pack_id, _, comment = _vote(found, packs)
    except PackError as error:
        change["state_reason"] = "not_planned"
        post_comment(api, issue, f"{error}\n\nTo change your rating, edit this issue (**...** at the top right of your "
                     "text, then **Edit**). It can stay closed. It's read again a few minutes after you save.", MARK)
    else:
        change.update(state_reason="completed", title=f"[RATING] {packs[pack_id]['name']}")
        if comment:
            labels.append(f"rated:{pack_id}"[:MAX_LABEL])
        if any(one["user"] and one["user"]["id"] == BOT_ID and one["body"].startswith(MARK)
               for one in api.get_all(f"issues/{issue}/comments")):
            post_comment(api, issue, "This rating counts now.", MARK)
    api.send("PUT", f"issues/{issue}/labels", {"labels": labels})
    api.send("PATCH", f"issues/{issue}", change)
    api.send("POST", "actions/workflows/publish.yml/dispatches", {"ref": "main"})


def _packs(folder: Path) -> dict[str, dict]:
    found = {}
    for path in folder.iterdir():
        if path.is_dir():
            try:
                found[path.name] = read_info(path)
            except PackError as error:
                print(for_log(f"{path.name}: {error}"))
    return found


def main(arguments: list[str]) -> int:
    match arguments:
        case ["answer", issue] if re.fullmatch("[0-9]{1,10}", issue):
            answer(Api(), int(issue), _packs(ROOT / "packs"))
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
