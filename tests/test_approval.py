# SPDX-License-Identifier: LGPL-3.0-only
import unittest

import support  # noqa: F401 (the path to scripts/)
from fake_api import BOT, FakeApi
from approval import approved, post_status
from github_api import ApiError
from packlib import OWNER_ID

OWNER, PLAYER = (OWNER_ID, "Marthisdil"), (1, "some-player")
HELPER, OTHER_HELPER = (2, "a-helper"), (3, "b-helper")
BOT_USER = (BOT["id"], BOT["login"])


class Case(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.api.permissions = {OWNER[1]: (OWNER_ID, "admin"), HELPER[1]: (2, "write"), OTHER_HELPER[1]: (3, "write")}
        self.submission()

    def submission(self, by=PLAYER, issue=7):
        """What apply leaves: the bot's pull request for somebody's issue."""
        self.api.add_issue(issue, "the form", user=by)
        self.number = self.api.add_pull(f"submission-{issue}", BOT_USER)

    def yes(self):
        good, why = approved(self.api, self.number)
        self.assertTrue(good, why)

    def no(self, why="."):
        good, text = approved(self.api, self.number)
        self.assertFalse(good)
        self.assertRegex(text, why)


class WhoApproved(Case):
    def test_nobody(self):
        self.no("Waiting for an approval")

    def test_the_owner(self):
        self.api.add_review(self.number, OWNER)
        self.yes()

    def test_the_owner_for_their_own_pack(self):
        self.submission(by=OWNER, issue=8)
        self.api.add_review(self.number, OWNER)
        self.yes()

    def test_a_helper(self):
        for permission in ("write", "admin"):
            with self.subTest(permission):
                self.api.permissions[HELPER[1]] = (2, permission)
                self.api.add_review(self.number, HELPER)
                self.yes()

    def test_a_helper_for_their_own_pack(self):
        self.submission(by=HELPER, issue=8)
        self.api.add_review(self.number, HELPER)
        self.no("own")
        self.api.add_review(self.number, OTHER_HELPER)
        self.yes()

    def test_a_helper_who_was_renamed_is_still_the_submitter(self):
        self.submission(by=(2, "old-name"), issue=8)
        self.api.add_review(self.number, HELPER)
        self.no("own")

    def test_somebody_without_write_access(self):
        self.api.permissions["triage"] = (5, "triage")
        for user in (PLAYER, (4, "a-stranger"), (5, "triage")):
            with self.subTest(user):
                self.api.add_review(self.number, user)
                self.no()

    def test_a_name_that_somebody_else_has_now(self):
        self.api.add_review(self.number, (4, HELPER[1]))
        self.no()

    def test_an_account_that_is_gone(self):
        self.api.add_review(self.number, None)
        self.no()
        real = self.api.get

        def get(path, **query):
            if path.startswith("collaborators/"):
                raise ApiError(404, "made up")
            return real(path, **query)

        self.api.get = get
        self.api.add_review(self.number, HELPER)
        self.no()

    def test_github_being_down_is_not_a_no(self):
        def down(path, **query):
            raise ApiError(503, "made up")
        self.api.get = down
        with self.assertRaises(ApiError):
            approved(self.api, self.number)

    def test_a_bot(self):
        self.api.permissions[BOT["login"]] = (BOT["id"], "write")
        self.api.permissions["b"] = (6, "admin")
        self.api.add_review(self.number, BOT_USER, kind="Bot")
        self.api.add_review(self.number, (6, "b"), kind="Bot")
        self.no()


class WhichReviewCounts(Case):
    def test_only_for_the_newest_commit(self):
        self.api.add_review(self.number, OWNER)
        self.api.push("submission-7")
        self.no("changed after")
        self.api.add_review(self.number, OWNER)
        self.yes()

    def test_dismissed(self):
        self.api.add_review(self.number, OWNER)["state"] = "DISMISSED"
        self.no()

    def test_the_same_person_wants_changes_now(self):
        self.api.add_review(self.number, OWNER)
        self.api.add_review(self.number, OWNER, "CHANGES_REQUESTED")
        self.no()
        self.api.add_review(self.number, OWNER)
        self.yes()

    def test_a_comment_afterwards_changes_nothing(self):
        self.api.add_review(self.number, OWNER)
        for state in ("COMMENTED", "PENDING"):
            self.api.add_review(self.number, OWNER, state)
        self.yes()

    def test_other_reviews_are_not_approvals(self):
        for state in ("COMMENTED", "PENDING", "CHANGES_REQUESTED", "DISMISSED", "SOMETHING_NEW"):
            with self.subTest(state):
                self.api.reviews.clear()
                self.api.add_review(self.number, OWNER, state)
                self.no()

    def test_a_stranger_cannot_take_an_approval_away(self):
        self.api.add_review(self.number, OWNER)
        self.api.add_review(self.number, (4, "a-stranger"), "CHANGES_REQUESTED")
        self.yes()


class ByHand(Case):
    def test_the_owner_opened_and_merged_it(self):
        self.number = self.api.add_pull("feature/packs", OWNER)
        self.no()
        self.api.merge(self.number, by=OWNER)
        self.yes()

    def test_a_helper_merged_the_owners(self):
        self.number = self.api.add_pull("feature/packs", OWNER)
        self.api.merge(self.number, by=HELPER)
        self.no()

    def test_the_owner_merged_somebody_elses(self):
        self.api.merge(self.number, by=OWNER)
        self.no()

    def test_a_helpers(self):
        self.number = self.api.add_pull("feature/packs", HELPER)
        self.api.add_review(self.number, HELPER)  # GitHub doesn't allow it either
        self.no("own")
        self.api.add_review(self.number, OTHER_HELPER)
        self.yes()

    def test_a_helpers_for_another_ones_submission(self):
        self.api.add_issue(8, "the form", user=OTHER_HELPER)
        self.number = self.api.add_pull("submission-8", HELPER)
        for user in (HELPER, OTHER_HELPER):
            self.api.add_review(self.number, user)
            self.no("own")
        self.api.add_review(self.number, OWNER)
        self.yes()

    def test_the_bots_without_a_submission_is_the_owners(self):
        # A helper's own workflow can open one as the bot, and nobody could tell whose pack it is.
        for branch in ("something", "submission-", "submission-7x", "submission-07", "submission-9", "x/submission-7"):
            with self.subTest(branch):
                self.number = self.api.add_pull(branch, BOT_USER)
                self.api.add_review(self.number, HELPER)
                self.no("owner")
                self.api.add_review(self.number, OWNER)
                self.yes()

    def test_the_branch_of_a_pull_request_is_not_a_submission(self):
        self.api.add_issue(8, "", user=PLAYER, pull_request={})
        self.number = self.api.add_pull("submission-8", BOT_USER)
        self.api.add_review(self.number, HELPER)
        self.no("owner")

    def test_another_place(self):
        for more in ({"base": "other"}, {"repo": "a-helper/packs"}, {"repo": None}):
            with self.subTest(more):
                self.number = self.api.add_pull("submission-7", OWNER, **more)
                self.api.add_review(self.number, OWNER)
                self.no("main")
                self.api.merge(self.number, by=OWNER)
                self.no("main")


class Status(Case):
    def status(self):
        post_status(self.api, self.number)
        return self.api.status(self.api.branches["submission-7"]).get("reviewer-check")

    def test_it_follows_the_reviews(self):
        self.assertEqual(self.status(), "pending")
        review = self.api.add_review(self.number, OWNER)
        self.assertEqual(self.status(), "success")
        review["state"] = "DISMISSED"
        self.assertEqual(self.status(), "pending")

    def test_a_new_commit_starts_again(self):
        self.api.add_review(self.number, OWNER)
        self.assertEqual(self.status(), "success")
        self.api.push("submission-7")
        self.assertEqual(self.status(), "pending")

    def test_the_same_again_writes_nothing(self):
        self.api.add_review(self.number, OWNER)
        self.status()
        self.api.writes.clear()
        self.status()
        self.assertEqual(self.api.writes, [])

    def test_only_a_status_is_written(self):
        self.api.add_review(self.number, OWNER)
        self.status()
        [(method, path, body)] = self.api.writes
        self.assertEqual((method, path), ("POST", "statuses/" + self.api.branches["submission-7"]))
        self.assertEqual((body["context"], body["state"]), ("reviewer-check", "success"))

    def test_the_commit_that_was_looked_at_gets_it(self):
        self.api.add_review(self.number, OWNER)
        looked_at, real = self.api.branches["submission-7"], self.api.get_all

        def get_all(path, **query):
            found = real(path, **query)
            self.api.push("submission-7")  # just then
            return found

        self.api.get_all = get_all
        post_status(self.api, self.number)
        self.assertEqual([one["sha"] for one in self.api.statuses], [looked_at])


if __name__ == "__main__":
    unittest.main()
