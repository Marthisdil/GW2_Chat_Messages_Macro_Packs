# SPDX-License-Identifier: LGPL-3.0-only
import json
import unittest

from support import INFO, SAMPLE, chain, folder, info, line, macro, pack
from packlib import (LANGUAGES, MAX_FILE, OWNER_ID, TYPES, PackError, check_info, clean_line, clean_tags, dump,
                     facts, make_id, marked, name_tree, valid_id)


class MakeId(unittest.TestCase):
    def test_id_from_name(self):
        for name, wanted in (("Dragon's End: fast run", "dragons-end-fast-run"),
                             ("Dragon’s End", "dragons-end"),
                             ("Équipe Métá!", "equipe-meta"),
                             ("  -- Raids -- ", "raids")):
            self.assertEqual(make_id(name, set(), 7), wanted)

    def test_name_with_nothing_for_an_id_uses_the_issue(self):
        self.assertEqual(make_id("团队", set(), 7), "pack-7")
        self.assertEqual(make_id("团a队", set(), 7), "pack-7")

    def test_never_ends_like_a_version(self):
        self.assertEqual(make_id("My run v2", set(), 7), "my-run-v2-pack")
        cut = make_id("a" * 57 + " v2 and more", set(), 7)  # only the cut makes it end in -v2
        self.assertTrue(valid_id(cut), cut)

    def test_never_a_name_windows_keeps_for_itself(self):
        for name in ("con", "prn", "aux", "nul", "com1", "lpt9"):
            self.assertEqual(make_id(name.capitalize(), set(), 7), name + "-pack")

    def test_taken_id_gets_the_next_number(self):
        self.assertEqual(make_id("Raids", {"raids"}, 7), "raids-2")
        self.assertEqual(make_id("Raids", {"raids", "raids-2"}, 7), "raids-3")

    def test_long_name_is_cut_so_the_number_fits(self):
        made = make_id("a" * 60, {"a" * 60}, 7)
        self.assertEqual(made, "a" * 58 + "-2")

    def test_every_id_made_is_valid(self):
        names = ("a b", "x v2", "Con", "é" * 60, "ab " * 20, "v 2", "-v2", "a-v" * 20, "'''", "ﬁx me")
        for name in names:
            taken = set()
            for _ in range(12):
                made = make_id(name, taken, 7)
                self.assertTrue(valid_id(made), (name, made))
                self.assertNotIn(made, taken)
                taken.add(made)


class ValidId(unittest.TestCase):
    def test_good(self):
        for good in ("abc", "end-of-dragons-de", "raids-2", "a" * 60, "x-v2-pack"):
            self.assertTrue(valid_id(good), good)

    def test_bad(self):
        for bad in ("ab", "A-b", "-ab", "ab-", "a--b", "x-v2", "../x", "nul", "a" * 61, "", "abc\n",
                    "a b", "a_b", "é-é-é", "a٣b", None, 123, ["abc"]):
            self.assertFalse(valid_id(bad), bad)


class CleanText(unittest.TestCase):
    def test_line_joins_white_space(self):
        self.assertEqual(clean_line("  a \n b ", "name", 3, 60), "a b")
        self.assertEqual(clean_line("a\r\n\tb", "name", 3, 60), "a b")

    def test_line_length(self):
        for bad in ("a", "", "   ", "a" * 61):
            with self.assertRaises(PackError):
                clean_line(bad, "name", 3, 60)
        self.assertEqual(clean_line("a" * 60, "name", 3, 60), "a" * 60)

    def test_line_refuses_hidden_characters(self):
        for hidden in ("\u202e", "\u200b", "\x00", "\ud800", "\ue000"):
            with self.assertRaisesRegex(PackError, "name.*U\\+%04X" % ord(hidden)):
                clean_line("ab%scd" % hidden, "name", 3, 60)

    def test_line_refuses_blank_letters_but_not_emoji(self):
        for blank in ("\u3164", "\u115f", "\u1160", "\uffa0", "\u2800", "\u034f", "\U000e0100", "\U000e01ef"):
            with self.subTest(ascii(blank)), self.assertRaisesRegex(PackError, "hidden"):
                clean_line(blank * 3, "name", 3, 60)
        self.assertEqual(clean_line("Raids \u2694\ufe0f", "name", 3, 60), "Raids \u2694\ufe0f")

    def test_tags(self):
        self.assertEqual(clean_tags("Meta, meta ,Jade Sea,"), ["meta", "jade sea"])
        self.assertEqual(clean_tags(""), [])
        self.assertEqual(len(clean_tags(",".join("abcdefghijklmno"))), 15)

    def test_tags_refused(self):
        for bad in (",".join("abcdefghijklmnop"), "a" * 31, "a\u202eb"):
            with self.assertRaises(PackError):
                clean_tags(bad)

    def test_errors_never_repeat_what_the_player_wrote(self):
        for call in (lambda: clean_line("@everyone" * 10, "name", 3, 60),
                     lambda: clean_tags("@everyone" * 10)):
            with self.assertRaises(PackError) as caught:
                call()
            self.assertNotIn("@", str(caught.exception))


class CheckInfo(unittest.TestCase):
    def test_good(self):
        check_info(info())
        check_info(info(tags=[], official=True, machine_translated=True, version=12, language="other"))

    def test_missing_field(self):
        for field in INFO:
            bad = info()
            del bad[field]
            with self.subTest(field), self.assertRaises(PackError):
                check_info(bad)

    def test_bad_values(self):
        bad = {
            "extra": 1, "id": "x-v2", "name": "a", "description": "a" * 301, "type": "nope",
            "language": "English", "tags": "meta", "author": "", "submitter": "some-player",
            "version": 0, "added": "2026-12-25T13:32:31", "updated": "2026-13-45T13:32:31Z",
            "official": 1, "machine_translated": "no",
        }
        for field, value in bad.items():
            with self.subTest(field), self.assertRaises(PackError):
                check_info(info(**{field: value}))

    def test_more_bad_values(self):
        for field, value in (("version", True), ("version", "1"), ("version", 1.0), ("type", []),
                             ("name", " Raids"), ("name", None), ("name", "a\nbc"), ("tags", ["Meta"]),
                             ("tags", ["a,b"]), ("tags", ["a", "a"]), ("tags", [1]), ("tags", [""]),
                             ("added", None), ("added", "2026-12-25T13:32:31Z\n"),
                             ("submitter", {"id": "1", "name": "x"}), ("submitter", {"id": True, "name": "x"}),
                             ("submitter", {"id": 0, "name": "x"}), ("submitter", {"id": 1}),
                             ("submitter", {"id": 1, "name": "x", "mail": "y"}),
                             ("submitter", {"id": 1, "name": "@x"}), ("submitter", {"id": 1, "name": ""})):
            with self.subTest(field, value=value), self.assertRaises(PackError):
                check_info(info(**{field: value}))

    def test_not_an_object(self):
        for bad in (None, [], "x"):
            with self.assertRaises(PackError):
                check_info(bad)


class NameTree(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(name_tree(SAMPLE), {"chains": [["f", "Test", [["c", "Meta", ["Formup", "Boss"]]]]]})

    def test_all_sections_in_the_packs_order(self):
        made = pack([macro("B"), folder("A", macro("C"))], [chain("D", macro("E"))], [macro("F")])
        self.assertEqual(name_tree(made), {"library": ["B", ["f", "A", ["C"]]],
                                           "chains": [["c", "D", ["E"]]], "scheduled": ["F"]})

    def test_malformed_pack_is_refused(self):
        deep = macro("x")
        for _ in range(7):
            deep = folder("f", deep)
        for bad in (None, [], {}, {"format": 1}, {"format": 1, "root": []},
                    {"format": True, "root": {"children": []}},
                    {"format": 1, "root": {"children": {}}},
                    pack([macro(None)]), pack([macro("")]), pack(["x"]), pack([{"type": "macro", "name": "x"}]),
                    pack([{"type": "folder", "name": "x"}]), pack([{"type": "nope", "name": "x"}]),
                    pack([chain("chain in the library")]), pack([], [macro("macro outside a chain")]),
                    pack([], [chain("c", chain("chain in a chain"))]), pack([], [chain("c", folder("f"))]),
                    pack([], [], [chain("scheduled chain")]), pack([macro("x", "not a line")]),
                    pack([macro("x", {"channel": "say"})]), pack([macro("x", {"channel": 1, "message": "a"})]),
                    pack([macro("x", line("a", whisper_to=1))]), pack([macro("x", note=1)]),
                    pack([], [chain("x", chain_note=[])]), pack([macro("x", map_ids=["1"])]),
                    pack([macro("x", map_ids=[True])]), pack([macro("x", game_modes=["nope"])]),
                    pack([macro("x", cooldown_sec="5")]), pack([deep]),
                    pack(scheduled=[macro("x", schedule="sound")]), pack(scheduled=[macro("x", schedule=None)]),
                    pack(scheduled=[folder("x", schedule=None)])):
            with self.subTest(bad), self.assertRaises(PackError):
                name_tree(bad)
            with self.subTest(bad), self.assertRaises(PackError):
                facts(bad)

    def test_a_whole_library_isnt_an_export(self):
        for kind in ("library", None, ["export"]):
            with self.subTest(kind), self.assertRaises(PackError):
                name_tree({**pack([macro("x")]), "kind": kind})
        without = pack([macro("x")])
        del without["kind"]
        with self.assertRaises(PackError):
            name_tree(without)

    def test_what_a_macro_isnt_supposed_to_have_is_never_walked(self):
        odd = pack([macro("x", children=[{"cooldown_sec": "not checked"}])])
        self.assertEqual((name_tree(odd), facts(odd)["macros"]), ({"library": ["x"]}, 1))

    def test_six_levels_are_fine(self):
        deep = macro("x")
        for _ in range(6):
            deep = folder("f", deep)
        self.assertEqual(facts(pack([deep]))["folders"], 6)


class Facts(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(facts(SAMPLE), {"folders": 1, "chains": 1, "macros": 2, "map_ids": [1422],
                                         "game_modes": [], "needs_advanced": False, "export_format": 2})

    def test_filters_of_all_items_together(self):
        made = pack([folder("A", macro("B", map_ids=[50, 15], game_modes=["wvw"]), map_ids=[15],
                            game_modes=["pve", "wvw"])], [chain("C", macro("D", map_ids=[9]))])
        self.assertEqual((facts(made)["map_ids"], facts(made)["game_modes"]), ([9, 15, 50], ["pve", "wvw"]))

    def test_cooldown_needs_advanced(self):
        self.assertTrue(facts(pack([macro("A", cooldown_sec=5)]))["needs_advanced"])
        self.assertFalse(facts(pack([macro("A", cooldown_sec=0)]))["needs_advanced"])


class Dump(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(dump({"b": "é", "a": [1]}), '{\n  "a": [\n    1\n  ],\n  "b": "é"\n}\n'.encode())


class Marked(unittest.TestCase):
    def test_bytes(self):
        made = marked(dump(SAMPLE), info(version=2))
        self.assertEqual(made, dump({**SAMPLE, "pack": {
            "id": "library-test", "version": 2, "name": "Library test", "author": "Some Player"}}))

    def test_a_mark_that_was_there_is_replaced(self):
        for there in ({"id": "end-of-dragons", "version": 9, "more": 1}, 5, None):
            with self.subTest(there):
                self.assertEqual(marked(dump({**SAMPLE, "pack": there}), info()), marked(dump(SAMPLE), info()))

    def test_names_stay_as_they_are(self):
        names = {"name": 'Équipe "团队" \\ x', "author": "Jörg \U0001f409"}
        self.assertEqual({key: json.loads(marked(dump(SAMPLE), info(**names)))["pack"][key] for key in names}, names)

    def test_at_most_1_mb(self):
        def of(size):
            return dump(pack([macro("Hi", line("x" * size))]))
        room = 1024 * 1024 - len(marked(of(0), info()))
        self.assertEqual(len(marked(of(room), info())), MAX_FILE)
        with self.assertRaisesRegex(PackError, "over 1 MB"):
            marked(of(room + 1), info())


class Tables(unittest.TestCase):
    def test_the_designs_lists(self):
        self.assertEqual(TYPES, {
            "metas": "Metas and world bosses", "raids": "Raids and strikes", "fractals": "Fractals",
            "dungeons": "Dungeons", "wvw": "WvW", "pvp": "PvP", "squad": "Squad leading",
            "guild": "Guild", "roleplay": "Roleplay", "fun": "Fun and greetings", "other": "Other"})
        self.assertEqual(LANGUAGES, {"en": "English", "de": "German", "fr": "French", "es": "Spanish",
                                     "zh": "Chinese", "other": "Other"})
        self.assertEqual(OWNER_ID, 98221)


if __name__ == "__main__":
    unittest.main()
