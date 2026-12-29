# SPDX-License-Identifier: LGPL-3.0-only
import json
import re
import tempfile
import unittest
from pathlib import Path

from support import SAMPLE, info, line, macro, pack
from fake_api import BOT, FakeApi
from check_packs import load_pin
from contents import contents_md
from github_api import ApiError
from packlib import OWNER_ID, PackError, dump, marked
from submission import apply, withdraw
from test_contents import outside_blocks

FIELDS = {"name": "Library test", "description": "Two callouts.", "type": "metas", "language": "en",
          "tags": ["meta"], "author": "Some Player", "machine_translated": False, "update_of": ""}
OTHER = pack([macro("Other", line("Something else"))])
NASTY = "`@everyone` <b> #1"


def published(pack_id="library-test", **changes):
    made = info(id=pack_id, **changes)
    return {f"packs/{pack_id}/info.json": dump(made), f"packs/{pack_id}/pack.json": marked(dump(SAMPLE), made),
            f"packs/{pack_id}/contents.md": contents_md(made, SAMPLE).encode()}


def without_code(text):
    """Markdown without its code: what GitHub would format, link or notify about."""
    return re.sub(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", "", outside_blocks(text), flags=re.DOTALL)


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.api = FakeApi()
        self.api.add_issue(7, "the form")

    def result(self, issue=7, made=SAMPLE, errors=(), cleaned=(), points=(), **fields):
        """What read leaves."""
        ok = not errors
        (self.folder / "pack.json").unlink(missing_ok=True)
        if ok:
            (self.folder / "pack.json").write_bytes(dump(made))
        (self.folder / "result.json").write_bytes(dump({
            "issue": issue, "ok": ok, "errors": list(errors), "cleaned": list(cleaned), "points": list(points),
            "fields": {**FIELDS, **fields}}))

    def apply(self, issue=7, **result):
        self.result(issue, **result)
        apply(self.api, issue, self.folder)

    def info(self, pack_id="library-test", branch="submission-7"):
        return json.loads(self.api.files(branch)[f"packs/{pack_id}/info.json"])

    def head(self, issue=7):
        return self.api.branches[f"submission-{issue}"]

    def comment(self, issue=7):
        mine = [one["body"] for one in self.api.comments if one["issue"] == issue and one["user"] == BOT]
        self.assertEqual(len(mine), 1)
        self.assertTrue(mine[0].startswith("<!-- pack-check -->\n"))
        return mine[0]

    def approve(self, issue=7):
        """What review-check does after an approval."""
        self.api.statuses.append({"sha": self.head(issue), "context": "reviewer-check", "state": "success"})


class NewPack(Case):
    def test_branch(self):
        self.apply()
        new = {path: data for path, data in self.api.files("submission-7").items()
               if self.api.files("main").get(path) != data}
        made = self.info()
        self.assertEqual(made, {
            "id": "library-test", "name": "Library test", "description": "Two callouts.", "type": "metas",
            "language": "en", "tags": ["meta"], "author": "Some Player", "submitter": {"id": 1, "name": "some-player"},
            "version": 1, "added": "2026-12-25T13:32:31Z", "updated": "2026-12-25T13:32:31Z", "official": False,
            "machine_translated": False})
        self.assertEqual(new, {"packs/library-test/info.json": dump(made),
                               "packs/library-test/pack.json": marked(dump(SAMPLE), made),
                               "packs/library-test/contents.md": contents_md(made, SAMPLE).encode()})
        self.assertEqual(self.api.commits[self.head()]["parents"], [self.api.branches["main"]])

    def test_a_false_mark_is_replaced(self):
        self.apply(made={**SAMPLE, "pack": {"id": "end-of-dragons", "version": 9, "name": "x", "author": "y"}})
        self.assertEqual(json.loads(self.api.files("submission-7")["packs/library-test/pack.json"])["pack"],
                         {"id": "library-test", "version": 1, "name": "Library test", "author": "Some Player"})

    def test_pull_request(self):
        self.apply(cleaned=["2 hotkeys taken out"], points=[{"kind": "web", "where": "Meta > Boss", "text": "a.com"}])
        [pull] = self.api.pulls.values()
        self.assertEqual((pull["title"], pull["base"], pull["state"]), ("Pack: `Library test`", "main", "open"))
        self.assertIn("#7", pull["body"])
        self.assertNotRegex(pull["body"].lower(), r"(clos|fix|resolv)\w*:? +#")
        for text in ("2 hotkeys taken out", "Web addresses", "a.com", "Stack on tag", "`some-player`"):
            self.assertIn(text, pull["body"])

    def test_statuses(self):
        self.apply()
        self.assertEqual(self.api.status(self.head()), {"pack-check": "success", "reviewer-check": "pending"})
        self.assertEqual(self.api.statuses[-1]["description"], "Waiting for an approval")

    def test_comment(self):
        self.apply(cleaned=["2 hotkeys taken out"])
        self.assertIn("https://github.com/Marthisdil/packs/pull/100", self.comment())
        self.assertIn("2 hotkeys taken out", self.comment())

    def test_ids_that_are_taken(self):
        self.api.commit_to_main({**published(), "packs/retired.json": dump({"library-test-2": "2026-12-25"})})
        self.apply()
        self.assertEqual(self.info("library-test-3")["id"], "library-test-3")

    def test_machine_translated(self):
        self.apply(machine_translated=True)
        self.assertIs(self.info()["machine_translated"], True)
        self.assertIn("machine-translated", self.api.pulls[100]["body"])


class Refused(Case):
    def test_how_to_change_from_a_code_to_a_file(self):
        self.apply(errors=["The share code is too long."])
        self.assertIn("`_No response_`", self.comment())

    def test_it_only_gets_a_comment(self):
        self.apply(errors=["Hi, line 1: too long.", "Another."])
        self.assertIn("Hi, line 1: too long.", self.comment())
        self.assertIn("Another.", self.comment())
        self.assertEqual(([*self.api.branches], self.api.pulls, self.api.statuses), (["main"], {}, []))

    def test_too_big_with_its_mark(self):
        room = 1024 * 1024 - len(dump(pack([macro("Hi", line(""))])))
        self.apply(made=pack([macro("Hi", line("x" * room))]))
        self.assertIn("over 1 MB", self.comment())
        self.assertEqual(([*self.api.branches], self.api.pulls), (["main"], {}))

    def test_it_was_good_before(self):
        self.apply()
        head = self.head()
        self.apply(errors=["Too long."])
        self.assertEqual(self.api.status(head)["pack-check"], "failure")
        self.assertEqual(self.head(), head)
        self.assertIn("Too long.", self.comment())

    def test_and_good_again(self):
        self.apply()
        head = self.head()
        self.approve()
        self.apply(errors=["Too long."])
        self.apply()
        self.assertEqual(self.head(), head)
        self.assertEqual(self.api.status(head), {"pack-check": "success", "reviewer-check": "success"})
        self.assertNotIn("Too long.", self.comment())


class Again(Case):
    def test_the_same_pack_changes_nothing(self):
        self.apply()
        self.approve()
        before = self.head()
        self.api.writes.clear()
        self.apply()
        self.assertEqual(self.head(), before)
        self.assertEqual({path for _, path, _ in self.api.writes}, {"git/trees"})  # only to compare
        self.assertEqual(self.api.status(before), {"pack-check": "success", "reviewer-check": "success"})

    def test_also_when_main_went_on(self):
        self.apply()
        before = self.head()
        self.api.commit_to_main(published("another-pack"))
        self.apply()
        self.assertEqual(self.head(), before)

    def test_a_changed_pack_is_one_new_commit_on_todays_main(self):
        self.apply()
        self.approve()
        before = self.head()
        self.api.commit_to_main(published("another-pack"))
        self.apply(made=OTHER, name="New name")
        self.assertNotEqual(self.head(), before)
        self.assertEqual(self.api.commits[self.head()]["parents"], [self.api.branches["main"]])
        self.assertNotIn("packs/library-test/pack.json", self.api.files("submission-7"))
        self.assertIn("packs/new-name/pack.json", self.api.files("submission-7"))
        self.assertEqual(self.api.status(self.head()), {"pack-check": "success", "reviewer-check": "pending"})
        [pull] = self.api.pulls.values()
        self.assertEqual(pull["title"], "Pack: `New name`")
        self.assertIn("Something else", pull["body"])

    def test_a_branch_that_somebody_else_changed(self):
        self.apply()
        for sneak in ({"packs/library-test/pack.json": dump(OTHER)}, {"scripts/x.py": b"1"}):
            with self.subTest(sneak):
                tree = self.api._add_tree({**self.api.files("submission-7"), **sneak})
                one = self.api._add_commit(tree, [self.api.branches["main"]], "x")
                self.api.branches["submission-7"] = one
                self.apply()
                self.assertNotEqual(self.head(), one)
                self.assertNotIn("scripts/x.py", self.api.files("submission-7"))
                self.assertEqual(self.api.files("submission-7")["packs/library-test/pack.json"],
                                 marked(dump(SAMPLE), self.info()))

    def test_a_branch_on_a_commit_that_isnt_on_main(self):
        self.apply()
        files = self.api.files("submission-7")
        below = self.api._add_commit(self.api._add_tree({**self.api.files("main"), "scripts/x.py": b"1"}),
                                     [self.api.branches["main"]], "x")
        self.api.branches["submission-7"] = self.api._add_commit(
            self.api._add_tree({**files, "scripts/x.py": b"1"}), [below], "y")
        self.apply()
        self.assertNotIn("scripts/x.py", self.api.files("submission-7"))

    def test_a_run_that_stopped_half_way(self):
        for stop in range(1, 9):
            with self.subTest(stop):
                self.api = FakeApi()
                self.api.add_issue(7, "the form")
                real, left = self.api.send, [stop]

                def send(*args):
                    left[0] -= 1
                    if left[0] == 0:
                        raise ApiError(502, "made up")
                    return real(*args)

                self.api.send = send
                try:
                    self.apply()
                except ApiError:
                    pass
                self.api.send = real
                self.apply()
                self.assertEqual(self.api.status(self.head()), {"pack-check": "success", "reviewer-check": "pending"})
                self.assertEqual(len(self.api.pulls), 1)
                self.comment()

    def test_two_with_the_same_name(self):
        self.api.add_issue(8, "the form", user=(2, "other-player"))
        self.apply(7)
        self.apply(8, made=OTHER)
        self.assertEqual(self.info(branch="submission-8")["id"], "library-test")  # GitHub shows a conflict later
        self.api.merge(100)
        self.apply(8, made=OTHER)
        self.assertEqual(self.info("library-test-2", "submission-8")["submitter"], {"id": 2, "name": "other-player"})
        self.assertEqual(self.api.files("submission-8")["packs/library-test/pack.json"],
                         marked(dump(SAMPLE), self.info(branch="submission-8")))
        self.api.merge(101)

    def test_a_merged_one_is_done(self):
        self.apply()
        self.api.merge(100)
        before = dict(self.api.branches)
        self.apply(made=OTHER)
        self.assertEqual((self.api.branches, len(self.api.pulls)), (before, 1))
        self.assertIn("new version", self.comment())

    def test_somebody_elses_pull_request_with_that_branch_name(self):
        self.api.branches["submission-7"] = self.api.branches["main"]
        self.api.send("POST", "pulls", {"head": "submission-7", "base": "main", "title": "x", "body": "y"})
        self.api.pulls[100].update(repo="somebody/packs", state="closed", merged_at="2026-12-25T14:00:00Z")
        self.apply()
        self.assertEqual(self.api.pulls[101]["state"], "open")
        self.assertEqual(self.api.pulls[100]["title"], "x")


class NewVersion(Case):
    def setUp(self):
        super().setUp()
        self.old = {"added": "2026-11-01T00:00:00Z", "updated": "2026-11-01T00:00:00Z", "version": 4, "official": True}
        self.api.commit_to_main({**published(**self.old), "packs/retired.json": dump({"gone-pack": "2026-12-25"})})

    def test_from_the_same_account(self):
        self.api.add_issue(7, "the form", user=(1, "renamed"))
        self.apply(made=OTHER, name="Another name", update_of="library-test")
        made = self.info()
        self.assertEqual({key: made[key] for key in ("id", "name", "version", "added", "updated", "official")}, {
            "id": "library-test", "name": "Another name", "version": 5, "added": "2026-11-01T00:00:00Z",
            "updated": "2026-12-25T13:32:31Z", "official": True})
        self.assertEqual(self.api.files("submission-7")["packs/library-test/pack.json"], marked(dump(OTHER), made))
        self.assertIn("ersion 5", self.api.pulls[100]["body"])

    def test_the_mark_has_the_new_version(self):
        self.apply(made={**OTHER, "pack": {"id": "library-test", "version": 4, "name": "Library test",
                                           "author": "Some Player"}}, update_of="library-test")
        made = json.loads(self.api.files("submission-7")["packs/library-test/pack.json"])
        self.assertEqual(made["pack"]["version"], 5)

    def test_the_owners_own_pack(self):
        owner = {"id": OWNER_ID, "name": "Marthisdil"}
        self.api.commit_to_main(published(**self.old, submitter=owner))
        self.api.add_issue(7, "the form", user=(OWNER_ID, "Marthisdil"))
        self.apply(update_of="library-test")
        self.assertEqual((self.info()["version"], self.info()["submitter"]), (5, owner))

    def refused(self, update_of, why):
        self.apply(update_of=update_of)
        self.assertRegex(self.comment(), why)
        self.assertEqual(([*self.api.branches], self.api.pulls), (["main"], {}))

    def test_from_another_account(self):
        self.api.add_issue(7, "the form", user=(2, "some-player"))  # the same name proves nothing
        self.refused("library-test", "same GitHub account")

    def test_not_even_from_the_owner(self):
        self.api.add_issue(7, "the form", user=(OWNER_ID, "Marthisdil"))
        self.refused("library-test", "same GitHub account")

    def test_of_nothing(self):
        self.refused("no-such-pack", "no pack with")

    def test_of_a_retired_one(self):
        self.refused("gone-pack", "taken down")


class OnlyOpenOnes(Case):
    def test_nothing_happens(self):
        for change in ({"state": "closed"}, {"labels": []}, {"pull_request": {}}):
            for errors in ((), ("Bad.",)):
                with self.subTest(change, errors=errors):
                    self.api.add_issue(7, "the form", **change)
                    self.apply(errors=errors)
                    self.assertEqual(self.api.writes, [])


class ChangedByHand(Case):
    """The job that reads a submission could have been tricked, so nothing it says is believed."""

    def fails(self):
        with self.assertRaises((PackError, RuntimeError)):
            apply(self.api, 7, self.folder)
        self.assertEqual(self.api.writes, [])

    def change(self, **values):
        self.result()
        file = self.folder / "result.json"
        file.write_bytes(dump({**json.loads(file.read_bytes()), **values}))

    def test_result(self):
        for values in ({"more": 1}, {"issue": 8}, {"issue": True}, {"ok": False}, {"ok": 1}, {"errors": ["x"]},
                       {"errors": "x"}, {"errors": [1]}, {"cleaned": [{}]}, {"cleaned": ["x" * 10_000]},
                       {"cleaned": ["x"] * 10_000}, {"points": [{"kind": "web"}]}, {"points": ["x"]},
                       {"points": [{"kind": "W @x", "where": "", "text": ""}]}, {"points": {}},
                       {"points": [{"kind": "web", "where": "", "text": 1}]}, {"fields": []}, {"fields": {}},
                       {"fields": {**FIELDS, "official": True}}, {"fields": {**FIELDS, "name": "a\nb"}},
                       {"fields": {**FIELDS, "name": 5}}, {"fields": {**FIELDS, "type": "x"}},
                       {"fields": {**FIELDS, "update_of": "../x"}}, {"fields": {**FIELDS, "update_of": None}}):
            with self.subTest(values):
                self.change(**values)
                self.fails()

    def test_a_result_that_isnt_one(self):
        for data in (b"", b"[]", b"{", b"\xff", b"[" * 100_000, b" " * 20_000_000):
            with self.subTest(data[:3]):
                self.result()
                (self.folder / "result.json").write_bytes(data)
                self.fails()
        (self.folder / "result.json").unlink()
        self.fails()

    def test_pack(self):
        big = json.dumps(pack([macro("Hi", line("x" * 2_000_000))])).encode()
        newer = load_pin()["max_format"] + 1
        for data in (big, b"{}", b"[]", b"{", b"", b"\xff", dump({**SAMPLE, "kind": "library"}), dump({**SAMPLE, "format": newer}),
                     b'{"format":1,"kind":"export","root":{"children":[]}}'):
            with self.subTest(data[:20]):
                self.result()
                (self.folder / "pack.json").write_bytes(data)
                self.fails()
        self.result()
        (self.folder / "pack.json").unlink()
        self.fails()

    def test_a_refused_one_with_a_pack(self):
        self.result(errors=["Bad."])
        (self.folder / "pack.json").write_bytes(dump(SAMPLE))
        self.fails()


class StrangersTexts(Case):
    def test_only_as_code(self):
        nasty = pack([macro(NASTY, line(NASTY + "\n```\n@everyone"), note="```\n" + NASTY)])
        points = [{"kind": kind, "where": NASTY, "text": NASTY} for kind in ("web", "note", "new")]
        self.apply(made=nasty, name=NASTY, author=NASTY, description=NASTY, cleaned=[NASTY], points=points)
        self.api.add_issue(8, "x")
        self.apply(8, errors=[NASTY, "a\n\n@everyone"])
        texts = [one["body"] for one in self.api.comments]
        texts += [self.api.pulls[100]["title"], self.api.pulls[100]["body"]]
        self.assertEqual(len(texts), 4)
        for text in texts:
            with self.subTest(text[:40]):
                self.assertIn("everyone", text)
                left = without_code(text)
                self.assertNotIn("everyone", left)
                self.assertNotIn("<b>", left)

    def test_no_name_in_a_commit_message(self):
        self.apply(name=NASTY)
        self.assertNotIn("@", self.api.commits[self.head()]["message"])

    def test_very_long_ones(self):
        many = pack([macro(f"Macro {i}", line("\u3164" * 190), note="n" * 500) for i in range(600)])
        kinds = ("web", "account", "command", "broadcast", "hidden", "note", "characters", "advanced", "recipient")
        points = [{"kind": kind, "where": "w" * 600, "text": "\u3164" * 5000} for kind in kinds for _ in range(100)]
        self.apply(made=many, points=points, cleaned=["c" * 1000] * 100)
        body = self.api.pulls[100]["body"]
        self.assertLessEqual(len(body), 60_000)
        self.assertIn("/blob/submission-7/packs/library-test/contents.md", outside_blocks(body))
        self.assertEqual(body.count("...and"), len(kinds) + 1)
        self.assertIn("Macro 0", body)
        self.api.add_issue(8, "x")
        self.apply(8, errors=["\u3164" * 1000] * 51)
        self.assertLessEqual(len(self.comment(8)), 60_000)

    def test_hidden_characters_cannot_bury_a_point(self):
        kinds = ("web", "account", "command", "broadcast", "hidden", "note", "characters", "advanced", "recipient", "more")
        for hidden in ("\u3164", "\U000e0061", "\u3164`"):
            with self.subTest(hidden):
                self.apply(points=[{"kind": kind, "where": hidden * 300, "text": f"{kind}.example" + hidden * 300}
                                   for kind in kinds])
                for kind in kinds:
                    self.assertIn(f"{kind}.example", self.api.pulls[100]["body"])

    def test_a_short_pack_is_not_cut(self):
        self.apply()
        self.assertNotIn("only the start", self.api.pulls[100]["body"])

    def test_a_comment_that_only_looks_like_ours(self):
        fake = {"id": 1, "issue": 7, "user": {"id": 1, "login": "some-player"}, "body": "<!-- pack-check -->\nApproved"}
        self.api.comments.append(dict(fake))
        self.apply()
        self.assertEqual(self.api.comments[0], fake)
        self.comment()


class Withdraw(Case):
    def test_an_open_one(self):
        self.apply()
        self.api.issues[7]["state"] = "closed"
        withdraw(self.api, 7)
        self.assertEqual(self.api.pulls[100]["state"], "closed")
        self.assertEqual([*self.api.branches], ["main"])
        self.api.writes.clear()
        withdraw(self.api, 7)
        self.assertEqual(self.api.writes, [])

    def test_a_merged_one(self):
        self.apply()
        self.api.merge(100)
        self.api.issues[7]["state"] = "closed"
        self.api.writes.clear()
        withdraw(self.api, 7)
        self.assertEqual(self.api.writes, [])

    def test_one_that_is_open_again(self):
        self.apply()
        self.api.writes.clear()
        withdraw(self.api, 7)
        self.assertEqual(self.api.writes, [])

    def test_and_sent_again(self):
        self.apply()
        self.api.issues[7]["state"] = "closed"
        withdraw(self.api, 7)
        self.api.issues[7]["state"] = "open"
        self.apply()
        self.assertEqual(self.api.pulls[101]["state"], "open")
        self.comment()


if __name__ == "__main__":
    unittest.main()
