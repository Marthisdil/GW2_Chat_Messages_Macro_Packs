# SPDX-License-Identifier: LGPL-3.0-only
import hashlib
import io
import json
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import main, mock

from support import SAMPLE, chain, folder, line, macro, pack
from test_publish import HELPER, OWNER, PublishCase
from test_submission_apply import NASTY, OTHER
import build_site
from github_api import ApiError
from packlib import MAX_FILE, PackError, dump

HOST, LIST = "marthisdil.github.io", "/packs/packs.json"
MAPS = "api.guildwars2.com"
NOW = "2026-12-25T15:00:00Z"


class SiteCase(PublishCase):
    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site, self.out = Path(temp.name) / "site", Path(temp.name) / "_site"
        self.site.mkdir()
        self.map_names = {1422: "Dragon's End", 15: "Queensdale"}
        self.web = {}  # the website as it is now: {path: bytes}
        self.asked = []  # the ids of each question for maps
        for patch in (mock.patch("build_site.fetch", self.fetch), mock.patch("build_site._now", lambda: NOW)):
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self, host, path, limit):
        if host == HOST:
            if path not in self.web:
                raise ApiError(404, "made up")
            if len(self.web[path]) > limit:
                raise PackError("made up")
            return self.web[path]
        self.assertEqual(host, MAPS)
        start, _, ids = path.partition("&ids=")
        self.assertEqual(start, "/v2/maps?lang=en")
        ids = [int(one) for one in ids.split(",")]
        self.asked.append(ids)
        if self.map_names is None:
            raise TimeoutError("made up")
        found = [{"id": one, "name": self.map_names[one]} for one in ids if one in self.map_names]
        if not found:
            raise ApiError(404, "made up")
        return json.dumps(found).encode()

    def publish(self, issue=7, **result):
        self.submit(issue, **result)
        self.run_all()

    def build(self):
        """The problems. The website's next version is in self.out."""
        return build_site.build(self.api, self.packs, self.checkout(), self.site, self.out)

    def deploy(self):
        self.web = {"/packs/" + path.relative_to(self.out).as_posix(): path.read_bytes()
                    for path in self.out.rglob("*") if path.is_file()}

    def read(self, name="packs.json"):
        return json.loads((self.out / name).read_bytes())

    def listed(self):
        ids = [one["id"] for one in self.read()["packs"]]
        self.assertEqual(sorted(path.stem for path in (self.out / "packs").iterdir()), ids)
        self.assertEqual(list(self.read("ratings.json")["packs"]), ids)
        return ids


class TheLists(SiteCase):
    def test_nothing(self):
        self.assertEqual(self.build(), [])
        self.assertEqual(self.read(), {"format": 1, "updated": NOW, "packs": []})
        self.assertEqual(self.read("ratings.json"), {"format": 1, "updated": NOW, "packs": {}})
        self.assertEqual(self.asked, [])

    def test_a_pack(self):
        self.publish()
        self.assertEqual(self.build(), [])
        data = self.api.files("main")["packs/library-test/pack.json"]
        self.assertEqual(self.read(), {"format": 1, "updated": NOW, "packs": [{
            "id": "library-test", "name": "Library test", "description": "Two callouts.", "type": "metas",
            "language": "en", "tags": ["meta"], "author": "Some Player", "version": 1,
            "added": "2026-12-25T13:32:31Z", "updated": "2026-12-25T13:32:31Z",
            "official": False, "machine_translated": False,
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "export_format": 2,
            "needs_advanced": False, "game_modes": [], "maps": [{"id": 1422, "name": "Dragon's End"}],
            "folders": 1, "chains": 1, "macros": 2,
            "tree": {"chains": [["f", "Test", [["c", "Meta", ["Formup", "Boss"]]]]]}}]})
        self.assertEqual((self.out / "packs" / "library-test.json").read_bytes(), data)
        self.assertEqual(self.listed(), ["library-test"])

    def test_scheduled_macros_need_a_newer_addon(self):
        timed = macro("Timed", line("Now"), schedule={"kind": "every", "every_min": 5})
        self.publish(name="Timed", made=pack(scheduled=[folder("Times", timed)]))
        self.publish(8, name="Empty", made={**OTHER, "format": 3, "scheduled": {"children": []}})
        self.build()
        self.assertEqual({one["id"]: one.get("min_addon") for one in self.read()["packs"]},
                         {"empty": None, "timed": "2026.12.26.0130"})

    def test_a_scheduled_macros_sound_needs_an_even_newer_addon(self):
        for issue, sound in enumerate(("chimes", "default", "off"), 7):  # an older addon knows none of them
            timed = macro("Timed", line("Now"), schedule={"kind": "every", "every_min": 5, "sound": sound})
            self.publish(issue, name=f"With {sound}", made=pack(scheduled=[folder("Times", timed)]))
        self.build()
        self.assertEqual({one["id"]: one.get("min_addon") for one in self.read()["packs"]},
                         dict.fromkeys(("with-chimes", "with-default", "with-off"), "2026.12.28.2303"))

    def test_nothing_about_the_submitters_account(self):
        self.publish(by=(987654321, "secret-account"))
        self.build()
        for path in self.out.rglob("*.json"):
            for text in ("987654321", "secret-account", "submitter"):
                self.assertNotIn(text, path.read_text(encoding="utf-8"))

    def test_sorted_and_compact(self):
        for issue, name in enumerate(("Zulu", "Équipe 团队", "Alpha 2", "Alpha"), 7):
            self.submit(issue, name=name, made=pack([macro(name, line("x"))]))
        self.run_all()
        self.build()
        self.assertEqual(self.listed(), ["alpha", "alpha-2", "equipe", "zulu"])
        for name in ("packs.json", "ratings.json"):
            text = (self.out / name).read_text(encoding="utf-8")
            self.assertEqual(text, json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":")))
        self.assertIn("团队", (self.out / "packs.json").read_text(encoding="utf-8"))

    def test_only_published_versions(self):
        self.submit(approve=None)
        self.submit(8, name="Good one", made=OTHER)
        self.run_all()
        self.assertEqual(self.build(), [])  # the owner has an issue about the other one
        self.assertEqual(self.listed(), ["good-one"])
        self.submit(9, made=SAMPLE, update_of="good-one")  # and the run that publishes it failed
        self.assertEqual(self.build(), [])
        self.assertEqual(self.listed(), [])  # the website didn't list the earlier version, so nobody checked it

    def test_a_draft_and_an_unfinished_release(self):
        self.submit()
        data = self.api.files("main")["packs/library-test/pack.json"]
        self.api.add_release("library-test-v1", ["library-test.json"], draft=True, data=data)
        self.api.add_release("library-test-v1", ["other.json"], data=data)
        self.assertEqual((self.build(), self.listed()), ([], []))

    def test_a_broken_info_json(self):
        self.publish()
        self.api.commit_to_main({"packs/broken/info.json": b"{"})
        self.assertEqual((self.build(), self.listed()), ([], ["library-test"]))

    def test_a_pack_that_was_taken_down(self):
        self.publish()
        self.api.commit_to_main({"packs/retired.json": dump({"library-test": "2026-12-25"})})
        self.assertEqual((self.build(), self.listed()), ([], []))

    def test_downloads_of_all_versions(self):
        self.publish(name="Raids")
        self.publish(8, name="Raids 2", made=OTHER)
        self.publish(9, made=pack([macro("New", line("New"))]), update_of="raids")
        for release, count in zip(self.api.releases, (5, 70, 30)):
            release["assets"][0]["download_count"] = count
        self.api.releases[0]["assets"].append({**self.api.releases[0]["assets"][0], "name": "extra.json"})
        for tag in ("raids-v01", "raids-v1-v1", "x-raids-v1", "raids"):
            self.api.add_release(tag, ["raids.json"], downloads=1000)
        self.build()
        self.assertEqual(self.read("ratings.json")["packs"],
                         {"raids": {"downloads": 35}, "raids-2": {"downloads": 70}})

    def rate(self, number, account, pack_id, stars, comment="_No response_"):
        self.api.add_issue(number, f"### Pack\n\n{pack_id}\n\n### Rating\n\n{stars}\n\n### Comment\n\n{comment}",
                           ("rating",), state="closed", user=(account, "secret-account"))

    def test_ratings(self):
        self.publish()
        self.publish(8, name="Good one", made=OTHER)
        self.submit(9, name="Not published", made=pack([macro("New", line("New"))]), approve=None)
        self.api.releases[0]["assets"][0]["download_count"] = 5
        self.rate(20, 901, "library-test", 5, "Secret comment")
        self.rate(21, 902, "library-test", 4)
        self.rate(22, 901, "not-published", 1)
        self.assertEqual(self.build(), [])
        self.assertEqual(self.read("ratings.json")["packs"], {
            "good-one": {"downloads": 0},
            "library-test": {"downloads": 5, "votes": 2, "average": 4.5, "score": 4.5, "comments": 1}})
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assertNotRegex(path.read_text(encoding="utf-8").lower(), "secret|90[12]")

    def test_the_submitters_own_rating(self):
        self.publish()  # by account 1
        self.rate(20, 1, "library-test", 5)
        self.build()
        self.assertEqual(self.read("ratings.json")["packs"], {"library-test": {"downloads": 0}})

    def test_too_big(self):
        self.publish()
        with mock.patch("build_site.MAX_LIST", 300), self.assertRaisesRegex(RuntimeError, "packs.json"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_the_websites_own_files(self):
        self.build()
        (self.site / "index.html").write_text("Hi")
        (self.out / "old.html").write_text("Old")
        self.build()
        self.assertEqual({path.name for path in self.out.iterdir()},
                         {"index.html", "packs.json", "ratings.json", "packs"})


class WhatCounts(SiteCase):
    """A helper can edit releases, so nothing in one is trusted."""

    def left_out(self, why):
        problems = self.build()
        self.assertEqual(self.listed(), ["good-one"])
        self.assertEqual(len(problems), 1)
        self.assertRegex(problems[0], "^library-test: .*" + why)

    def setUp(self):
        super().setUp()
        self.publish(8, name="Good one", made=OTHER)

    def test_a_changed_file(self):
        self.publish()
        asset = self.api.releases[-1]["assets"][0]
        for change in ({"digest": "sha256:" + "0" * 64}, {"digest": None}, {"size": 1}):
            with self.subTest(change), mock.patch.dict(asset, change):
                self.left_out("release")
        self.assertEqual(self.build(), [])

    def test_a_changed_file_is_noticed_later_too(self):
        self.publish()
        self.build()
        self.deploy()
        self.api.releases[-1]["assets"][0]["digest"] = "sha256:" + "0" * 64
        self.left_out("release")

    def test_a_release_by_hand_of_a_pack_nobody_approved(self):
        # Publishing sees a finished release and has nothing to do.
        self.submit(by=HELPER, approve=HELPER)
        data = self.api.files("main")["packs/library-test/pack.json"]
        self.api.add_release("library-test-v1", ["library-test.json"], data=data)
        self.assertEqual(self.plan(), [])
        self.left_out("approv")

    def test_an_approval_is_asked_for_once(self):
        self.publish()
        self.build()
        self.deploy()
        with mock.patch.object(self.api, "get", wraps=self.api.get) as asked:
            self.assertEqual(self.build(), [])
        self.assertEqual([call.args for call in asked.call_args_list], [("releases",), ("issues",)])
        self.assertEqual(self.listed(), ["good-one", "library-test"])

    def test_the_website_knows_only_what_it_lists(self):
        self.publish()
        self.build()
        self.deploy()
        self.submit(9, made=OTHER, update_of="library-test", approve=None)
        data = self.api.files("main")["packs/library-test/pack.json"]
        self.api.add_release("library-test-v2", ["library-test.json"], data=data)
        self.left_out("approv")

    def test_what_it_says_about_a_listed_pack_is_approved_too(self):
        self.publish()
        self.build()
        self.deploy()
        path = "packs/library-test/info.json"
        info = json.loads(self.api.files("main")[path])
        for change in ({"official": True}, {"description": "Buy gold"}, {"name": "Other"}):
            with self.subTest(change):
                self.api.commit_to_main({path: dump({**info, **change})})  # with the same version and pack.json
                self.left_out("pull request")
        self.by_hand({path: dump({**info, "tags": ["better"]})})  # by the owner
        self.assertEqual(self.build(), [])
        self.assertEqual(self.read()["packs"][1]["tags"], ["better"])

    def test_the_website_being_down_changes_nothing(self):
        # An old approval may not count any more, so nothing is asked again because of a short outage.
        self.publish()
        self.build()
        self.deploy()
        self.api.permissions.clear()
        before = (self.out / "packs.json").read_bytes()
        for error in (ApiError(503, "made up"), TimeoutError("made up")):
            with self.subTest(error), mock.patch("build_site.fetch", side_effect=error), \
                    self.assertRaises(type(error)):
                self.build()
        self.assertEqual((self.out / "packs.json").read_bytes(), before)

    def test_a_website_that_makes_no_sense(self):
        self.publish()
        for data in (b"", b"[]", b"[" * 100_000, b"\xff", b'{"packs": 1}', b'{"packs": [1]}',
                     b'{"packs": [{"id": [], "version": {}, "sha256": [], "maps": []}]}',
                     b'{"packs": [{"id": "library-test"}]}'):
            with self.subTest(data[:40]):
                self.web = {LIST: data}
                self.assertEqual(self.build(), [])
                self.assertEqual(self.listed(), ["good-one", "library-test"])

    def test_github_being_down_changes_nothing(self):
        self.build()
        before = (self.out / "packs.json").read_bytes()
        self.publish()
        real = self.api.get
        for part in ("releases", "/reviews", "/pulls"):
            def get(path, /, **query):
                if part in path:
                    raise ApiError(502, "made up")
                return real(path, **query)
            with self.subTest(part), mock.patch.object(self.api, "get", get), self.assertRaises(ApiError):
                self.build()
        self.assertEqual((self.out / "packs.json").read_bytes(), before)


    def test_without_the_ratings_nothing_changes(self):  # and not: nobody has rated anything
        self.build()
        before = (self.out / "ratings.json").read_bytes()
        real = self.api.get_all

        def get_all(path, /, **query):
            if path == "issues":
                raise ApiError(502, "made up")
            return real(path, **query)
        with mock.patch.object(self.api, "get_all", get_all), self.assertRaises(ApiError):
            self.build()
        self.assertEqual((self.out / "ratings.json").read_bytes(), before)


class TheEarlierVersion(SiteCase):
    """It stays on the website while the version on main has no release."""

    def setUp(self):
        super().setUp()
        self.publish(8, name="Good one", made=OTHER)
        self.publish()
        self.build()
        self.deploy()
        self.before = self.read()["packs"]
        self.file = self.web["/packs/packs/library-test.json"]

    def update(self, approve=OWNER):
        self.submit(9, made=OTHER, update_of="library-test", description="Something new.", approve=approve)

    def stays(self):
        self.assertEqual(self.build(), [])
        self.listed()
        self.assertEqual(self.read()["packs"], self.before)
        self.assertEqual((self.out / "packs" / "library-test.json").read_bytes(), self.file)

    def goes(self):
        self.assertEqual(self.build(), [])
        self.assertEqual(self.listed(), ["good-one"])

    def test_when_the_run_failed(self):
        self.update()
        self.stays()

    def test_when_the_new_one_was_refused(self):
        self.update(approve=None)
        self.run_all()
        self.assertEqual(len(self.problems()), 1)
        self.stays()

    def test_as_long_as_it_takes(self):
        self.update()
        for _ in range(2):
            self.stays()
            self.deploy()
        self.run_all()
        self.assertEqual(self.build(), [])
        self.assertEqual([(one["id"], one["version"]) for one in self.read()["packs"]],
                         [("good-one", 1), ("library-test", 2)])
        self.assertNotEqual((self.out / "packs" / "library-test.json").read_bytes(), self.file)

    def test_its_downloads_still_count(self):
        self.update()
        self.api.releases[-1]["assets"][0]["download_count"] = 5
        self.stays()
        self.assertEqual(self.read("ratings.json")["packs"]["library-test"], {"downloads": 5})

    def test_its_ratings_still_count(self):
        self.update()
        TheLists.rate(self, 20, 5, "library-test", 4)
        TheLists.rate(self, 21, 1, "library-test", 1)  # the submitter's own
        self.stays()
        self.assertEqual(self.read("ratings.json")["packs"]["library-test"],
                         {"downloads": 0, "votes": 1, "average": 4.0, "score": 4.0, "comments": 0})

    def test_not_when_the_website_does_not_list_it(self):
        self.update()
        self.web.clear()
        self.goes()

    def test_not_when_it_was_taken_down(self):
        self.update()
        self.api.commit_to_main({"packs/retired.json": dump({"library-test": "2026-12-25"})})
        self.goes()

    def test_not_without_its_release(self):
        self.update()
        release = self.api.releases[-1]
        with mock.patch.dict(release, draft=True):
            self.goes()
        self.api.releases.remove(release)
        self.goes()

    def test_not_when_its_release_was_changed(self):
        self.update()
        asset = self.api.releases[-1]["assets"][0]
        for change in ({"digest": "sha256:" + "0" * 64}, {"digest": None}, {"size": 1}):
            with self.subTest(change), mock.patch.dict(asset, change):
                [problem] = self.build()
                self.assertRegex(problem, "^library-test: .*release")
                self.assertEqual(self.listed(), ["good-one"])

    def test_the_websites_file_is_not_the_listed_one(self):
        # The list and the file can come from two versions of the website for some minutes.
        self.update()
        before = (self.out / "packs.json").read_bytes()
        for data in (b"{}", self.file + b" ", b"x" * (MAX_FILE + 1)):
            with self.subTest(size=len(data)), self.assertRaisesRegex(RuntimeError, "library-test"):
                self.web["/packs/packs/library-test.json"] = data
                self.build()
        del self.web["/packs/packs/library-test.json"]
        with self.assertRaises(ApiError):
            self.build()
        self.assertEqual((self.out / "packs.json").read_bytes(), before)


class MapNames(SiteCase):
    def with_maps(self, *ids):
        self.publish(made=pack(chains=[chain("Meta", macro("x", line("x")), map_ids=list(ids))]))

    def names(self):
        self.build()
        return {one["id"]: one["name"] for one in self.read()["packs"][0]["maps"]}

    def test_an_id_that_does_not_exist(self):
        self.with_maps(15, 1422, 999999)
        self.assertEqual(self.names(), {15: "Queensdale", 1422: "Dragon's End", 999999: ""})

    def test_without_the_maps_the_old_names_stay(self):
        self.with_maps(15, 1422)
        self.names()
        self.deploy()
        self.map_names = None
        self.assertEqual(self.names(), {15: "Queensdale", 1422: "Dragon's End"})
        self.web.clear()
        self.assertEqual(self.names(), {15: "", 1422: ""})

    def test_200_at_a_time(self):
        self.map_names = {number: f"Map {number}" for number in range(1, 451)}
        self.with_maps(*self.map_names)
        self.assertEqual(self.names(), self.map_names)
        self.assertEqual([len(ids) for ids in self.asked], [200, 200, 50])

    def test_an_answer_that_makes_no_sense(self):
        self.with_maps(15)
        for answer in (b"", b"{}", b"[1]", b'[{"id": 15}]', b'[{"id": 15, "name": 3}]', b'[{"id": "15", "name": "x"}]',
                       b'[{"id": 15, "name": "' + b"x" * 500 + b'"}]'):
            with self.subTest(answer[:40]), mock.patch("build_site.fetch", lambda *_: answer):
                self.assertEqual(self.names(), {15: ""})


class TheCommand(SiteCase):
    def run_main(self, *arguments):
        said = io.StringIO()
        with mock.patch("build_site.Api", lambda: self.api), mock.patch("build_site.ROOT", self.site.parent), \
                redirect_stdout(said):
            code = build_site.main(list(arguments))
        return code, said.getvalue()

    def checkout(self):
        commit = super().checkout()
        packs = self.site.parent / "packs"
        packs.mkdir(exist_ok=True)
        for path in self.packs.rglob("*"):
            target = packs / path.relative_to(self.packs)
            target.mkdir(exist_ok=True) if path.is_dir() else target.write_bytes(path.read_bytes())
        return commit

    def test_exit_codes(self):
        self.publish()
        commit = self.checkout()
        self.assertEqual(self.run_main(commit)[0], 0)
        self.assertEqual(self.listed(), ["library-test"])
        self.api.releases[0]["assets"][0]["size"] = 1
        code, said = self.run_main(commit)
        self.assertEqual((code, self.listed()), (3, []))
        self.assertIn("library-test", said)
        self.assertEqual(self.run_main()[0], 2)

    def test_local(self):
        self.submit(name=NASTY + "x", made=pack([folder(NASTY, macro("x", line("x")))]), approve=OWNER)
        self.checkout()
        with mock.patch.object(self.api, "get", side_effect=AssertionError):
            self.assertEqual(self.run_main("--local", str(self.packs))[0], 0)
        self.assertEqual(self.read()["packs"][0]["name"], NASTY + "x")
        self.assertEqual(self.listed(), ["everyone-b-1x"])


if __name__ == "__main__":
    main()
