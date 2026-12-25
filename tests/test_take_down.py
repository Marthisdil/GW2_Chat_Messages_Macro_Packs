# SPDX-License-Identifier: LGPL-3.0-only
import contextlib
import io
import json
import unittest
from datetime import UTC, datetime
from unittest import mock

import support  # noqa: F401  (the path to scripts/)
from fake_api import BOT
from test_publish import HELPER, OWNER, PublishCase
from test_submission_apply import OTHER, published
import take_down
from approval import approved, post_status
from github_api import ApiError
from packlib import PackError, dump

BRANCH = "take-down-library-test"
NOW = datetime(2026, 12, 27, 23, 30, tzinfo=UTC)


class TakeDownCase(PublishCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch("take_down._now", return_value=NOW)
        self.now = patch.start()
        self.addCleanup(patch.stop)
        self.api.commit_to_main({**published(), **published("library-test-2"),
                                 "packs/retired.json": dump({"old-one": "2026-12-25"})})

    def take_down(self, pack_id="library-test"):
        take_down.take_down(self.api, pack_id)

    def pull(self):
        self.assertEqual(len(self.api.pulls), 1)
        return next(iter(self.api.pulls.values()))


class ItsPullRequest(TakeDownCase):
    def test_the_files(self):
        before = self.api.files("main")
        self.take_down()
        self.assertEqual(self.api.files("main"), before)
        after = self.api.files(BRANCH)
        self.assertEqual(json.loads(after["packs/retired.json"]), {"old-one": "2026-12-25", "library-test": "2026-12-27"})
        self.assertEqual({path: data for path, data in after.items() if path != "packs/retired.json"},
                         {path: data for path, data in before.items()
                          if path != "packs/retired.json" and not path.startswith("packs/library-test/")})
        self.assertEqual(after["packs/retired.json"], dump(json.loads(after["packs/retired.json"])))
        commit = self.api.commits[self.api.branches[BRANCH]]
        self.assertEqual(commit["parents"], [self.api.branches["main"]])
        self.assertEqual(commit["message"], "Take down library-test")

    def test_whatever_is_in_the_folder(self):
        self.api.commit_to_main({"packs/library-test/more/notes.txt": b"x", "packs/library-test/info.json": b"nonsense"})
        self.take_down()
        self.assertFalse([path for path in self.api.files(BRANCH) if path.startswith("packs/library-test/")])

    def test_the_pull_request(self):
        self.take_down()
        pull = self.pull()
        self.assertEqual((pull["branch"], pull["base"], pull["state"]), (BRANCH, "main", "open"))
        self.assertEqual(pull["title"], "Take down library-test")
        self.assertIn("never used again", pull["body"])

    def test_the_statuses(self):
        self.take_down()
        self.assertEqual(self.api.status(self.api.branches[BRANCH]),
                         {"pack-check": "success", "reviewer-check": "pending"})


class Refused(TakeDownCase):
    def refused(self, pack_id, why):
        self.api.writes.clear()
        with self.assertRaisesRegex(PackError, why):
            self.take_down(pack_id)
        self.assertEqual(self.api.writes, [])

    def test_an_unknown_id(self):
        self.refused("no-such-pack", "no pack with the id no-such-pack")

    def test_one_that_is_down_already(self):
        self.refused("old-one", "old-one was taken down already")

    def test_what_isnt_an_id(self):
        for wrong in ("", "retired.json", "../scripts", "Library-Test", "library-test\n", "a b", "::error::x"):
            with self.subTest(wrong):
                self.refused(wrong, "^That isn't a pack's id")


class Again(TakeDownCase):
    def test_an_open_one_is_made_again_on_main_as_it_is_now(self):
        self.take_down()
        old = self.api.branches[BRANCH]
        self.api.commit_to_main({"packs/library-test/info.json": published(version=2)["packs/library-test/info.json"],
                                 "packs/retired.json": dump({"another": "2026-12-26"})})
        self.take_down()
        self.assertEqual(self.pull()["state"], "open")
        self.assertNotEqual(self.api.branches[BRANCH], old)
        self.assertEqual(json.loads(self.api.files(BRANCH)["packs/retired.json"]),
                         {"another": "2026-12-26", "library-test": "2026-12-27"})
        self.assertEqual(self.api.status(self.api.branches[BRANCH])["pack-check"], "success")
        self.api.add_review(self.pull()["number"], OWNER)
        self.api.merge(self.pull()["number"])

    def test_a_closed_one_gets_a_new_pull_request(self):
        self.take_down()
        self.pull()["state"] = "closed"
        self.take_down()
        self.assertEqual([pull["state"] for pull in self.api.pulls.values()], ["closed", "open"])

    def test_it_stopped_half_way(self):
        real = self.api.send
        for stop in ("git/refs", "pulls", "statuses/"):
            with self.subTest(stop):
                def send(method, path, body):
                    if path.startswith(stop):
                        raise ApiError(502, "made up")
                    return real(method, path, body)
                with mock.patch.object(self.api, "send", send), contextlib.suppress(ApiError):
                    self.take_down()
        self.take_down()
        self.assertEqual(self.pull()["state"], "open")
        self.assertEqual(len(self.api.status(self.api.branches[BRANCH])), 2)

    def test_a_folder_that_came_back_keeps_its_date(self):
        self.api.commit_to_main({"packs/retired.json": dump({"library-test": "2026-12-25"})})
        self.take_down()
        self.assertEqual(json.loads(self.api.files(BRANCH)["packs/retired.json"]), {"library-test": "2026-12-25"})

    def test_a_forks_branch_of_that_name(self):
        self.api.add_pull(BRANCH, (3, "stranger"), repo="stranger/packs")
        del self.api.branches[BRANCH]
        self.take_down()
        self.assertEqual([pull["user"]["id"] for pull in self.api.pulls.values()], [3, BOT["id"]])


class ToTheEnd(TakeDownCase):
    def test_only_the_owner_can_approve_it(self):
        self.take_down()
        number, head = self.pull()["number"], self.api.branches[BRANCH]
        self.api.add_review(number, HELPER)
        self.assertFalse(approved(self.api, number)[0])
        self.api.add_review(number, OWNER)
        self.assertTrue(approved(self.api, number)[0])
        post_status(self.api, number)
        self.assertEqual(self.api.status(head)["reviewer-check"], "success")

    def test_publishing_deletes_its_releases(self):
        self.submit(name="Something", made=OTHER)
        self.run_all()
        self.assertEqual(self.tags(), ["something-v1"])
        self.take_down("something")
        self.assertEqual(self.tags(), ["something-v1"])
        self.api.merge(max(self.api.pulls))
        self.run_all()
        self.assertEqual((self.tags(), self.api.tags), ([], set()))
        self.assertNotIn("something", self.plan())


class Command(TakeDownCase):
    def run_main(self, *arguments):
        out = io.StringIO()
        with mock.patch("take_down.Api", return_value=self.api), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            return take_down.main(list(arguments)), out.getvalue()

    def test_fine(self):
        code, text = self.run_main("library-test")
        self.assertEqual(code, 0)
        self.assertIn(f"/pull/{self.pull()['number']}", text)

    def test_refused(self):
        self.assertEqual(self.run_main("no-such-pack"),
                         (1, "::error::There's no pack with the id no-such-pack. The website shows the id with the pack.\n"))
        code, text = self.run_main("x\n::stop-commands::y")
        self.assertEqual((code, text.count("\n")), (1, 1))
        self.assertNotIn("stop-commands", text)

    def test_wrong_arguments(self):
        self.assertEqual(self.run_main()[0], 2)
        self.assertEqual(self.run_main("a", "b")[0], 2)


if __name__ == "__main__":
    unittest.main()
