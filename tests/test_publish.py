# SPDX-License-Identifier: LGPL-3.0-only
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import main, mock

from support import ROOT, SAMPLE, line, macro, pack
from fake_api import BOT
from test_submission_apply import NASTY, OTHER, Case, published, without_code
import publish
from check_packs import load_pin
from contents import contents_md
from github_api import ApiError
from packlib import OWNER_ID, dump, marked
from submission import withdraw

FAKE = [sys.executable, str(ROOT / "tests" / "fake_pack_check.py")]
OWNER, PLAYER, HELPER = (OWNER_ID, "Marthisdil"), (1, "some-player"), (2, "a-helper")
SITE = "https://marthisdil.github.io/packs/"


class PublishCase(Case):
    """A repository whose pull requests were made by apply, and main checked out in a folder."""

    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.packs = Path(temp.name) / "packs"
        self.api.permissions = {HELPER[1]: (HELPER[0], "write")}
        self.made = []  # the calls of gh
        patch = mock.patch("publish._gh", self.gh)
        patch.start()
        self.addCleanup(patch.stop)

    def gh(self, *arguments):
        self.assertEqual(arguments[:2], ("release", "create"))
        tag, file, *options = arguments[2:]
        options = dict(option.split("=", 1) for option in options)
        self.assertEqual(set(options), {"--repo", "--target", "--latest", "--title", "--notes-file"})
        self.assertEqual((options["--repo"], options["--latest"]), (self.api.repo, "false"))
        self.assertNotIn(tag, [release["tag_name"] for release in self.api.releases])
        self.made.append({"tag": tag, "file": Path(file).name, "data": Path(file).read_bytes(),
                          "target": options["--target"], "title": options["--title"],
                          "notes": Path(options["--notes-file"]).read_text(encoding="utf-8")})
        self.api.add_release(tag, [Path(file).name], data=Path(file).read_bytes())

    def submit(self, issue=7, by=PLAYER, approve=OWNER, **result):
        """A pack sent with the form, approved and merged."""
        self.api.add_issue(issue, "the form", user=by)
        self.apply(issue, **result)
        number = max(self.api.pulls)
        if approve:
            self.api.add_review(number, approve)
        self.api.merge(number)
        return number

    def by_hand(self, files, opened=OWNER, merged=OWNER, branch="feature/by-hand"):
        """A pull request with these files that somebody made themselves."""
        number = self.api.add_pull(branch, opened)
        head = self.api.branches[branch]
        entries = [{"path": path, "mode": "100644", "type": "blob", "content": data.decode()}
                   for path, data in files.items()]
        base = self.api.commits[self.api.branches["main"]]["tree"]
        tree = self.api.send("POST", "git/trees", {"base_tree": base, "tree": entries})
        self.api.commits[head].update(tree=tree["sha"], parents=[self.api.branches["main"]])
        self.api.merge(number, by=merged)
        return number

    def checkout(self):
        shutil.rmtree(self.packs, ignore_errors=True)
        for path, data in self.api.files("main").items():
            if path.startswith("packs/"):
                file = self.packs.parent / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
        return self.api.branches["main"]

    def plan(self):
        self.checkout()
        return publish.waiting(self.api, self.packs)

    def verify(self):
        return publish.verify(self.api, self.packs, self.checkout(), FAKE)

    def release(self, result):
        sha = self.checkout()
        publish.release(self.api, self.packs, sha, result)

    def run_all(self):
        """The whole workflow."""
        result = self.verify() if self.plan() else publish.NOTHING
        self.release(result)
        return result

    def tags(self):
        return sorted(release["tag_name"] for release in self.api.releases)

    def problems(self):
        return [issue for issue in self.api.issues.values() if issue["labels"] == [{"name": "publishing-problem"}]]


class Plan(PublishCase):
    def test_nothing(self):
        self.assertEqual(self.plan(), [])

    def test_a_pack_without_its_release(self):
        self.submit()
        self.assertEqual(self.plan(), ["library-test"])
        self.api.add_release("library-test-v1", ["library-test.json"])
        self.assertEqual(self.plan(), [])
        self.submit(8, update_of="library-test", made=OTHER)
        self.assertEqual(self.plan(), ["library-test"])

    def test_a_release_that_is_not_finished(self):
        self.submit()
        self.api.add_release("library-test-v1", ["library-test.json"], draft=True)
        self.api.add_release("library-test-v1", ["something-else.json"])
        self.assertEqual(self.plan(), ["library-test"])

    def test_the_release_of_another_pack(self):
        self.submit()
        for tag in ("library-test-2-v1", "library-v1", "library-test-v10", "library-test-v01", "x-library-test-v1"):
            self.api.add_release(tag, ["library-test.json"])
        self.assertEqual(self.plan(), ["library-test"])

    def test_a_broken_pack_is_looked_at_too(self):
        self.api.commit_to_main({"packs/broken/info.json": b"{"})
        self.assertEqual(self.plan(), ["broken"])


class Verify(PublishCase):
    def good(self, version=1):
        self.assertEqual(self.verify(), {"good": [{"id": "library-test", "version": version}], "refused": []})

    def refused(self, why, version=1, folder="library-test"):
        result = self.verify()
        self.assertEqual(result["good"], [])
        [one] = result["refused"]
        self.assertEqual((one["folder"], one["version"]), (folder, version))
        self.assertRegex(one["why"], why)

    def test_an_approved_pack(self):
        self.submit()
        self.good()

    def test_approved_by_a_helper(self):
        self.submit(approve=HELPER)
        self.good()

    def test_nobody_approved_it(self):
        self.submit(approve=None)
        self.refused("approv")

    def test_only_the_submitter_approved_it(self):
        self.submit(by=HELPER, approve=HELPER)
        self.refused("own pack")

    def test_an_approval_after_the_merge_counts(self):
        number = self.submit(approve=None)
        self.api.add_review(number, OWNER)
        self.good()

    def test_the_owners_pull_request_by_hand(self):
        self.submit()
        files = {path: data for path, data in self.api.files("main").items() if path.startswith("packs/library-test/")}
        self.setUp()
        self.by_hand(files)
        self.good()

    def test_somebody_elses_pull_request_by_hand(self):
        self.submit()
        files = {path: data for path, data in self.api.files("main").items() if path.startswith("packs/library-test/")}
        self.setUp()
        self.by_hand(files, opened=HELPER)
        self.refused("approv")

    def test_a_push_without_a_pull_request(self):
        self.submit()
        info = json.loads(self.api.files("main")["packs/library-test/info.json"])
        self.api.commit_to_main({"packs/library-test/pack.json": marked(dump(OTHER), info)})
        self.refused("contents.md|pull request")

    def test_an_approved_commit_that_hides_another(self):
        # GitHub sorts commits by a date that anybody can make up, so the "newest" can be an older, approved one.
        number = self.submit()
        self.release(self.verify())
        self.submit(8, made=OTHER, update_of="library-test", approve=None)
        approved = next(sha for sha, pulls in self.api._from.items() if pulls == [number])
        with mock.patch.object(self.api, "_touching", lambda *_: [approved]):
            self.refused("approved", version=2)

    def test_info_json(self):
        self.submit()
        path = "packs/library-test/info.json"
        info = json.loads(self.api.files("main")[path])
        for data, version in ((b"{", None), (b"[" * 100_000, None), (dump({**info, "id": "other-id"}), None),
                              (dump({**info, "version": 0}), None), (dump({**info, "extra": 1}), None)):
            with self.subTest(data[:80]):
                self.api.commit_to_main({path: data})
                self.refused("info.json", version)

    def test_a_folder_that_is_no_id(self):
        self.api.commit_to_main({"packs/No Id @x/info.json": b"{}"})
        self.refused(".", None, "No Id @x")

    def test_a_retired_id(self):
        self.submit()
        self.api.commit_to_main({"packs/retired.json": dump({"library-test": "2026-12-25"})})
        self.refused("taken down")

    def test_the_version_is_newer_than_the_newest_release(self):
        self.submit()
        self.release(self.verify())
        self.submit(8, made=OTHER, update_of="library-test")
        self.good(2)
        self.api.add_release("library-test-v7", ["library-test.json"])
        self.refused("version 7", 2)

    def test_a_version_that_was_never_published(self):
        # Of several runs that wait GitHub keeps the last, so two quick merges can leave the first one out.
        self.submit()
        self.submit(8, made=OTHER, update_of="library-test")
        self.good(2)

    def test_pack_check_refuses_it(self):
        self.submit()
        for how, why in (("refuse", f"refused at format {load_pin()['max_format']}"), ("change", "PackCheck makes")):
            with self.subTest(how):
                self.api.commit_to_main({"packs/library-test/pack.json": dump({**SAMPLE, "fake": how})})
                self.refused(why)

    def test_a_mark_that_is_not_its_own(self):
        self.submit()
        self.api.commit_to_main({"packs/library-test/pack.json": dump(SAMPLE)})
        self.refused("PackCheck makes")

    def test_a_pack_check_that_cannot_run_refuses_nothing(self):
        self.submit()
        self.api.commit_to_main({"packs/library-test/pack.json": dump({**SAMPLE, "fake": "crash"})})
        with self.assertRaises(RuntimeError):
            self.verify()

    def test_github_being_down_refuses_nothing(self):
        self.submit()
        sha, real = self.checkout(), self.api.get
        for part in ("/pulls", "/reviews", "issues/", "git/trees"):
            def get(path, /, **query):
                if part in path:
                    raise ApiError(502, "made up")
                return real(path, **query)
            with self.subTest(part), mock.patch.object(self.api, "get", get), self.assertRaises(ApiError):
                publish.verify(self.api, self.packs, sha, FAKE)

    def test_contents_md(self):
        self.submit()
        self.api.commit_to_main({"packs/library-test/contents.md": b"# Nice pack\n"})
        self.refused("contents.md")

    def test_the_files_of_a_pack(self):
        self.submit()
        self.api.commit_to_main({"packs/library-test/more.json": b"{}"})
        self.refused("more.json|files")
        self.api.commit_to_main({}, removed=["packs/library-test/more.json", "packs/library-test/contents.md"])
        self.refused("files|contents.md")

    def test_the_submitter_is_the_issues_author(self):
        self.submit()
        self.api.add_issue(7, "the form", user=(5, "somebody-else"))
        self.refused("issue")
        del self.api.issues[7]
        self.refused("issue")

    def test_one_bad_pack_does_not_stop_the_others(self):
        self.submit(name="Bad one", approve=None)
        self.submit(8, name="Good one", made=OTHER)
        result = self.verify()
        self.assertEqual(result["good"], [{"id": "good-one", "version": 1}])
        self.assertEqual([one["folder"] for one in result["refused"]], ["bad-one"])

    def test_many_packs_of_one_pull_request(self):
        # GitHub allows a workflow 1,000 questions an hour, and our own packs come all at once.
        files = {}
        for number in range(30):
            files.update(published(f"pack-{number}", name=f"Pack {number}"))
        self.by_hand(files)
        self.assertEqual(len(self.plan()), 30)
        with mock.patch.object(self.api, "get", wraps=self.api.get) as asked:
            self.assertEqual(len(self.verify()["good"]), 30)
        self.assertLess(asked.call_count, 30 * 4)

    def test_a_reason_is_never_endless(self):
        self.submit()
        with mock.patch("publish.run_check", lambda *_: ({"errors": ["x" * 4000] * 51}, None)):
            [one] = self.verify()["refused"]
        self.assertLess(len(one["why"]), 3000)


class Release(PublishCase):
    def test_it(self):
        self.submit()
        self.run_all()
        [made] = self.made
        self.assertEqual((made["tag"], made["file"], made["title"]),
                         ("library-test-v1", "library-test.json", "Library test (version 1)"))
        self.assertEqual(made["data"], self.api.files("main")["packs/library-test/pack.json"])
        self.assertEqual(made["target"], self.api.branches["main"])
        for text in ("Two callouts.", "Some Player", "CC BY 4.0", SITE + "#pack=library-test"):
            self.assertIn(text, made["notes"])

    def test_the_issue_gets_the_link_and_is_closed(self):
        self.submit()
        self.run_all()
        self.assertEqual(self.api.issues[7]["state"], "closed")
        text = [one["body"] for one in self.api.comments if one["issue"] == 7][-1]
        self.assertIn(SITE + "#pack=library-test", text)
        self.assertIn("`library-test`", text)
        withdraw(self.api, 7)  # what closing starts
        self.assertEqual(self.tags(), ["library-test-v1"])

    def test_the_second_time_nothing_happens(self):
        self.submit(approve=None)
        self.submit(8, name="Good one", made=OTHER)
        self.run_all()
        self.api.writes.clear()
        self.made.clear()
        self.run_all()
        self.assertEqual((self.api.writes, self.made), ([], []))

    def test_a_new_version(self):
        self.submit()
        self.run_all()
        self.submit(8, made=OTHER, update_of="library-test")
        self.run_all()
        self.assertEqual(self.tags(), ["library-test-v1", "library-test-v2"])
        self.assertEqual(self.api.issues[8]["state"], "closed")

    def test_the_issue_of_a_version_that_was_left_out(self):
        self.submit()
        self.submit(8, made=OTHER, update_of="library-test")
        self.run_all()
        self.assertEqual(self.tags(), ["library-test-v2"])
        self.assertEqual([self.api.issues[number]["state"] for number in (7, 8)], ["closed", "closed"])

    def test_a_version_that_was_merged_during_the_run(self):
        self.submit()
        sha, result = self.checkout(), self.verify()
        self.submit(8, made=OTHER, update_of="library-test")
        publish.release(self.api, self.packs, sha, result)  # with the older folder
        self.assertEqual((self.tags(), self.made[0]["target"]), (["library-test-v1"], sha))
        self.assertEqual([self.api.issues[number]["state"] for number in (7, 8)], ["closed", "open"])

    def test_a_players_words_only_as_code(self):
        self.submit(name=NASTY + "x", author=NASTY, description=NASTY, made=pack([macro(NASTY, line("x"))]))
        self.run_all()
        for text in [self.made[0]["notes"]] + [one["body"] for one in self.api.comments]:
            for part in ("@everyone", "<b>", "#1"):
                self.assertNotIn(part, without_code(text))

    def test_a_refused_one(self):
        self.submit(approve=None)
        self.run_all()
        self.assertEqual((self.tags(), self.api.issues[7]["state"]), ([], "open"))
        [problem] = self.problems()
        self.assertEqual(problem["title"], "[PUBLISHING] library-test v1")
        self.assertIn("@Marthisdil", problem["body"])
        self.assertIn("approval", problem["body"])

    def test_a_refused_one_is_reported_once(self):
        self.submit(approve=None)
        self.run_all()
        self.run_all()
        self.assertEqual(len(self.problems()), 1)
        self.problems()[0]["state"] = "closed"  # the owner has seen it
        self.run_all()
        self.assertEqual(len(self.problems()), 1)

    def test_a_strangers_issue_does_not_stand_in_for_the_report(self):
        self.api.add_issue(50, "", ["publishing-problem"], user=PLAYER, title="[PUBLISHING] library-test v1")
        self.submit(approve=None)
        self.run_all()
        self.assertEqual(len(self.problems()), 2)

    def test_a_refused_folder_with_a_nasty_name(self):
        self.release({"good": [], "refused": [{"folder": NASTY, "version": None, "why": NASTY}]})
        [problem] = self.problems()
        for text in (problem["title"], problem["body"].replace("@Marthisdil", "", 1)):
            for part in ("@everyone", "<b>", "#1"):
                self.assertNotIn(part, without_code(text))

    def test_it_was_refused_and_is_approved_now(self):
        number = self.submit(approve=None)
        self.run_all()
        self.api.add_review(number, OWNER)
        self.run_all()
        self.assertEqual((self.tags(), self.api.issues[7]["state"]), (["library-test-v1"], "closed"))

    def test_only_the_versions_on_main(self):
        self.submit()
        for change in ({"version": 2}, {"id": "other"}, {"id": "../packs"}, {"version": "1"}, {"version": True},
                       {"more": 1}):
            with self.subTest(change), self.assertRaises(RuntimeError):
                self.release({"good": [{"id": "library-test", "version": 1, **change}], "refused": []})
        for broken in ({}, [], {"good": []}, {"good": [], "refused": [{}]}, {"good": {}, "refused": []}):
            with self.subTest(broken), self.assertRaises(RuntimeError):
                self.release(broken)
        self.assertEqual((self.made, self.problems()), ([], []))

    def test_a_run_that_stopped_half_way(self):
        self.submit()
        self.submit(8, name="Other", made=OTHER)
        real, left = self.api.send, 0

        def send(*arguments):
            nonlocal left
            if left == 0:
                raise ApiError(502, "made up")
            left -= 1
            return real(*arguments)

        for left in range(5):
            with mock.patch.object(self.api, "send", send):
                try:
                    self.run_all()
                except ApiError:
                    pass
        self.run_all()
        self.assertEqual(self.tags(), ["library-test-v1", "other-v1"])
        for issue in (7, 8):
            self.assertEqual(self.api.issues[issue]["state"], "closed")
            self.assertEqual(sum(one["issue"] == issue for one in self.api.comments), 2)

    def test_what_a_stopped_release_left(self):
        self.submit()
        self.api.add_release("library-test-v1", draft=True)
        self.api.add_release("library-test-v1", ["library-test.json"], draft=True)
        self.api.add_release("library-test-v1")  # its file is gone
        self.run_all()
        self.assertEqual(self.tags(), ["library-test-v1"])
        [asset] = self.api.releases[0]["assets"]
        self.assertEqual((asset["name"], asset["state"]), ("library-test.json", "uploaded"))

    def test_one_that_fails_does_not_stop_the_others(self):
        self.submit(name="Bad one")
        self.submit(8, name="Good one", made=OTHER)
        self.api.commit_to_main({"packs/retired.json": dump({"old-one": "2026-12-25"})})
        self.api.add_release("old-one-v1", ["old-one.json"])
        real = self.gh

        def gh(*arguments):
            if arguments[2] == "bad-one-v1":
                raise RuntimeError("made up")
            real(*arguments)

        with mock.patch("publish._gh", gh), self.assertRaisesRegex(RuntimeError, "bad-one"):
            self.run_all()
        self.assertEqual(self.tags(), ["good-one-v1"])
        self.assertEqual((self.api.issues[7]["state"], self.api.issues[8]["state"]), ("open", "closed"))

    def test_other_issues_stay_open(self):
        self.api.add_issue(9, "a pull request", pull_request={})
        self.api.add_issue(10, "not merged")
        self.apply(10, name="Not merged")
        self.api.add_issue(11, "a report", ["report"])
        self.submit()
        self.run_all()
        self.assertEqual([self.api.issues[number]["state"] for number in (9, 10, 11)], ["open"] * 3)


class Retired(PublishCase):
    def setUp(self):
        super().setUp()
        self.submit()
        self.run_all()
        self.submit(8, made=OTHER, update_of="library-test")
        self.run_all()
        self.submit(9, name="Library", made=OTHER)
        self.run_all()
        self.api.commit_to_main({"packs/retired.json": dump({"library-test": "2026-12-25"})},
                                removed=["packs/library-test/"])

    def test_its_releases_and_tags_go(self):
        self.api.add_release("library-test-v3", draft=True)
        self.api.add_release("something-v1")
        self.run_all()
        self.assertEqual(self.tags(), ["library-v1", "something-v1"])
        self.assertEqual(self.api.tags, {"library-v1", "something-v1"})
        self.api.writes.clear()
        self.run_all()
        self.assertEqual(self.api.writes, [])

    def test_a_tag_that_is_gone_already(self):
        self.api.tags.clear()
        self.run_all()
        self.assertEqual(self.tags(), ["library-v1"])

    def test_it_stopped_after_the_tag(self):
        real = self.api.send

        def send(method, path, body):
            if path.startswith("releases/"):
                raise ApiError(502, "made up")
            return real(method, path, body)

        with mock.patch.object(self.api, "send", send), self.assertRaises(ApiError):
            self.run_all()
        self.run_all()
        self.assertEqual((self.tags(), self.api.tags), (["library-v1"], {"library-v1"}))


class TheRealGh(Case):
    def test_an_error_is_one_harmless_line(self):
        program = "import sys; print('a\\n::error::x', file=sys.stderr); sys.exit(1)"
        with mock.patch("publish._GH", [sys.executable, "-c", program]):
            with self.assertRaises(RuntimeError) as caught:
                publish._gh("release", "create", "x")
        self.assertNotIn("\n", str(caught.exception))

    def test_arguments_arrive_as_they_are(self):
        program = "import sys; assert sys.argv[1:] == ['--title=$(x) `y` \"z\" & | %PATH%', 'é'], sys.argv"
        with mock.patch("publish._GH", [sys.executable, "-c", program]):
            publish._gh('--title=$(x) `y` "z" & | %PATH%', "é")


if __name__ == "__main__":
    main()
