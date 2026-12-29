# SPDX-License-Identifier: LGPL-3.0-only
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import ROOT, SAMPLES, info
from fake_api import BOT, FakeApi
import ratings
from packlib import PackError, dump
from ratings import RATE, answer, count, read_rating

GOOD = (SAMPLES / "issue_rate.md").read_text(encoding="utf-8")
OWN = "You shared this pack, so your own rating doesn't count."
PUBLISH = ("POST", "actions/workflows/publish.yml/dispatches", {"ref": "main"})
LONG = "a" * 60
PACKS = {pack_id: info(id=pack_id, name=name, submitter={"id": 9, "name": "submitter"}) for pack_id, name in (
    ("end-of-dragons", "End of Dragons"), ("core-tyria", "Core Tyria"), (LONG, "Long one"))}


def body(pack="end-of-dragons", rating="4", comment="_No response_"):
    return f"### Pack\n\n{pack}\n\n### Rating\n\n{rating}\n\n### Comment\n\n{comment}"


class ReadRating(unittest.TestCase):
    def test_good(self):
        self.assertEqual(read_rating(GOOD), ("end-of-dragons", 4, True))
        self.assertEqual(read_rating(GOOD.replace("\n", "\r\n")), ("end-of-dragons", 4, True))
        self.assertEqual(read_rating(body(" End-of-Dragons ", " 5 ")), ("end-of-dragons", 5, False))

    def test_refused(self):
        for bad in ("0", "6", "4.5", "5; rm", "five", "\u0664", "_No response_", "55", "-1", "5\n5"):
            with self.subTest(bad), self.assertRaisesRegex(PackError, "1 to 5"):
                read_rating(body(rating=bad))
        for bad in ("../x", "", "a", "end-of-dragons\ncore-tyria", "`@x`"):
            with self.subTest(bad), self.assertRaisesRegex(PackError, "id") as caught:
                read_rating(body(bad))
            self.assertNotIn("@", str(caught.exception))

    def test_not_the_form(self):
        for bad in (None, "", "5", body() + "\n\n### Rating\n\n5", body().replace("### Comment", "")):
            with self.subTest(bad), self.assertRaisesRegex(PackError, "\"Rate a pack\""):
                read_rating(bad)


class Count(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()

    def rate(self, number, account, *fields, labels=("rating",), text=None, **more):
        self.api.add_issue(number, body(*fields) if text is None else text, labels, user=(account, "x"), **more)

    def count(self):
        return count(list(self.api.issues.values()), PACKS)

    def test_the_numbers(self):
        self.rate(5, 1, "end-of-dragons", "5", state="closed")  # the newest, though it isn't the last in the list
        self.rate(1, 1, "end-of-dragons", "1", "An older comment")
        self.rate(2, 2, "end-of-dragons", "4", "Nice")
        self.rate(3, 1, "core-tyria", "2")
        self.assertEqual(self.count(), {
            "end-of-dragons": {"votes": 2, "average": 4.5, "score": 3.905, "comments": 1},  # (9 + 5 * 11/3) / 7
            "core-tyria": {"votes": 1, "average": 2.0, "score": 3.389, "comments": 0}})  # (2 + 5 * 11/3) / 6

    def test_no_votes(self):
        self.assertEqual(count([], PACKS), {})
        self.assertEqual(count([], {}), {})

    def test_what_does_not_count(self):
        self.rate(1, 9)  # the submitter's own
        self.rate(2, 1, "no-such-pack")
        self.rate(3, 1, pull_request={})
        self.rate(4, 1)
        self.api.issues[4]["user"] = None
        self.rate(5, 10137)  # "ghost": every deleted account
        self.rate(6, BOT["id"])
        self.rate(7, 1, labels=("report", "rated:end-of-dragons"))
        self.rate(8, 1, text="5")
        self.rate(9, 1, "end-of-dragons", "6")
        self.rate(10, 1, text=None)
        self.api.issues[10]["body"] = None
        self.assertEqual(self.count(), {})

    def test_the_newest_valid_one_counts(self):
        self.rate(1, 1, "end-of-dragons", "3")
        self.rate(2, 1, "end-of-dragons", "6")
        self.rate(3, 1, "end-of-dragons", "5", labels=())  # taken out by the owner
        self.assertEqual(self.count()["end-of-dragons"]["average"], 3.0)

    def test_the_submitter_may_rate_other_packs(self):
        with mock.patch.dict(PACKS, {"core-tyria": info(id="core-tyria", submitter={"id": 8, "name": "x"})}):
            self.rate(1, 9, "core-tyria")
            self.assertEqual(self.count()["core-tyria"]["votes"], 1)


class Answer(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()

    def rate(self, *fields, text=None, labels=("rating",), user=(1, "some-player")):
        self.api.add_issue(7, body(*fields) if text is None else text, labels, user=user, title="[RATING] ")

    def answer(self):
        self.api.writes.clear()
        answer(self.api, 7, PACKS)
        self.assertEqual([write for write in self.api.writes if "dispatches" in write[1]], [PUBLISH])
        self.assertEqual(self.api.writes[-1], PUBLISH)  # when everything else is there
        return self.api.issues[7]

    def labels(self):
        return [label["name"] for label in self.api.issues[7]["labels"]]

    def comments(self):
        return [one["body"] for one in self.api.comments]

    def counts(self, *labels, name="End of Dragons"):
        issue = self.answer()
        self.assertEqual((issue["title"], issue["state"], issue["state_reason"]),
                         (f"[RATING] {name}", "closed", "completed"))
        self.assertEqual(self.labels(), ["rating", *labels])

    def refused(self, why):
        issue = self.answer()
        self.assertEqual((issue["state"], issue["state_reason"], self.labels()), ("closed", "not_planned", ["rating"]))
        [comment] = self.comments()
        self.assertTrue(comment.startswith("<!-- rating -->\n"))
        self.assertIn(why, comment)
        return comment

    def test_a_good_one(self):
        self.rate("end-of-dragons", "4", "Nice")
        self.counts("rated:end-of-dragons")
        self.assertEqual(self.comments(), [])

    def test_without_a_comment(self):
        self.rate()
        self.counts()

    def test_a_long_id(self):  # GitHub takes 50 characters
        self.rate(LONG, "4", "Nice")
        self.counts("rated:" + "a" * 44, name="Long one")

    def test_a_bad_one(self):
        for fields, why in ((("end-of-dragons", "5; @everyone"), "1 to 5"), (("no-such-everyone", "5"), "no pack"),
                            (("@everyone", "5", "@everyone"), "id")):
            with self.subTest(fields):
                self.api.comments.clear()
                self.rate(*fields)
                self.assertNotIn("everyone", self.refused(why))
                self.assertEqual(self.api.issues[7]["title"], "[RATING] ")

    def test_not_the_form(self):
        self.rate(text="5 of 5, @everyone")
        self.assertNotIn("everyone", self.refused("Rate a pack"))

    def test_the_submitters_own(self):
        self.rate(user=(9, "submitter"))
        self.refused(OWN)

    def test_a_bad_one_that_was_fixed(self):
        self.rate("end-of-dragons", "6")
        self.refused("1 to 5")
        self.api.issues[7].update(body=body("end-of-dragons", "5"))
        self.counts()
        self.assertEqual(self.comments(), ["<!-- rating -->\nThis rating counts now."])
        self.api.issues[7].update(body=body("end-of-dragons", "7"))
        self.refused("1 to 5")

    def test_another_pack_or_no_comment_any_more(self):
        self.rate("end-of-dragons", "4", "Nice")
        self.answer()
        self.api.issues[7].update(body=body("core-tyria", "4", "Nice"))
        self.counts("rated:core-tyria", name="Core Tyria")
        self.api.issues[7].update(body=body("core-tyria", "4"))
        self.counts(name="Core Tyria")

    def test_only_ratings(self):
        for change in ({"labels": [{"name": "rated:end-of-dragons"}]}, {"pull_request": {}}):
            with self.subTest(change):
                self.rate()
                self.api.issues[7].update(change)
                answer(self.api, 7, PACKS)
                self.assertEqual(self.api.writes, [])

    def test_a_strangers_comment_is_not_the_bots(self):
        self.rate()
        self.api.comments.append({"id": 1, "issue": 7, "user": {"id": 5}, "body": "<!-- rating -->\nHi"})
        self.counts()
        self.assertEqual(self.comments(), ["<!-- rating -->\nHi"])


class TheCommand(unittest.TestCase):
    def test_it_reads_the_packs_on_main(self):
        api = FakeApi()
        api.add_issue(7, body("library-test", "4"), ("rating",), title="[RATING] ")
        api.issues[7]["user"]["id"] = 5
        with tempfile.TemporaryDirectory() as temp:
            for name, data in (("library-test", dump(info())), ("broken", b"{")):
                folder = Path(temp) / "packs" / name
                folder.mkdir(parents=True)
                (folder / "info.json").write_bytes(data)
                (folder / "pack.json").write_bytes(b"{}")
            (Path(temp) / "packs" / "retired.json").write_bytes(b"{}")
            with mock.patch("ratings.Api", lambda: api), mock.patch("ratings.ROOT", Path(temp)), \
                    mock.patch("builtins.print") as said:
                self.assertEqual(ratings.main(["answer", "7"]), 0)
                self.assertIn("broken", said.call_args.args[0])
        self.assertEqual(api.issues[7]["title"], "[RATING] Library test")

    def test_wrong_arguments(self):
        for wrong in ([], ["answer"], ["answer", "7; rm"], ["answer", "\u0667"], ["count", "7"]):
            with self.subTest(wrong), mock.patch("builtins.print"):
                self.assertEqual(ratings.main(wrong), 2)


class TheFormItself(unittest.TestCase):
    """The addon fills in "pack" and "rating" by these ids, so they can't change."""

    def test_the_form(self):
        form = (ROOT / ".github" / "ISSUE_TEMPLATE" / "rate-a-pack.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^    id: (.*)$", form, re.MULTILINE), list(RATE))
        self.assertEqual(re.findall(r"^      label: (.*)$", form, re.MULTILINE), list(RATE.values()))
        self.assertEqual(re.findall(r"^  - type: (.*)$", form, re.MULTILINE), ["markdown", "input", "input", "textarea"])
        self.assertEqual(re.findall(r"^      required: (.*)$", form, re.MULTILINE), ["true", "true", "false"])
        self.assertIn('title: "[RATING] "\n', form)
        self.assertIn('labels: ["rating"]\n', form)


if __name__ == "__main__":
    unittest.main()
