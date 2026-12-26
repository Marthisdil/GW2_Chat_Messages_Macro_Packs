# SPDX-License-Identifier: LGPL-3.0-only
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from support import ROOT, chain, folder, info, line, macro, pack
import import_official
from contents import contents_md
from import_official import ABOUT, import_packs
from packlib import DESCRIPTION_LENGTH, OWNER_ID, PackError, check_info, clean_line, clean_tags, dump, marked, valid_id

FAKE = [sys.executable, str(ROOT / "tests" / "fake_pack_check.py")]
NOW, LATER = datetime(2026, 12, 26, 9, 0, tzinfo=UTC), datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
MADE_UP = {"two-maps": ("Callouts for two maps.", "first boss, second boss"),
           "one-map": ("Callouts for one map.", "a boss")}


def callouts(name, text="Form up at the camp", **fields):
    steps = macro("Formup", line(text, "map")), macro("Boss", line("Stack on tag", "squad"))
    return {**pack(chains=[folder(name, chain("Meta", *steps, map_ids=[1422]))]), **fields}


class ImportCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source, self.packs = Path(temp.name) / "from", Path(temp.name) / "packs"
        self.packs.mkdir()
        self.retire({})
        patch = mock.patch.dict(ABOUT, MADE_UP, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def retire(self, ids):
        (self.packs / "retired.json").write_bytes(dump(ids))

    def add(self, language, name, value):
        (self.source / language).mkdir(parents=True, exist_ok=True)
        (self.source / language / f"{name}.json").write_bytes(dump(value))

    def run_import(self, now=NOW):
        return import_packs(FAKE, self.source, self.packs, 2, now)

    def info(self, pack_id):
        return json.loads((self.packs / pack_id / "info.json").read_bytes())

    def files(self):
        return {path.relative_to(self.packs).as_posix(): path.read_bytes()
                for path in self.packs.rglob("*") if path.is_file()}

    def refused(self, why):
        before = self.files()
        with self.assertRaisesRegex(PackError, why):
            self.run_import()
        self.assertEqual(self.files(), before)


class NewPacks(ImportCase):
    def test_english(self):
        self.add("en", "two-maps", callouts("Two Maps"))
        self.assertEqual(self.run_import(), ["two-maps: version 1"])
        self.assertEqual(self.info("two-maps"), {
            "id": "two-maps", "name": "Two Maps", "description": "Callouts for two maps.", "type": "metas",
            "language": "en", "tags": ["first boss", "second boss"], "author": "Chat Messages",
            "submitter": {"id": OWNER_ID, "name": "Marthisdil"}, "version": 1,
            "added": "2026-12-26T09:00:00Z", "updated": "2026-12-26T09:00:00Z",
            "official": True, "machine_translated": False})

    def test_another_language(self):
        self.add("de", "two-maps_de", callouts("Zwei Karten (DE)"))
        self.assertEqual(self.run_import(), ["two-maps-de: version 1"])
        made = self.info("two-maps-de")
        self.assertEqual((made["id"], made["name"], made["language"], made["machine_translated"]),
                         ("two-maps-de", "Zwei Karten (DE)", "de", True))
        self.assertEqual((made["description"], made["tags"]), ("Callouts for two maps.", ["first boss", "second boss"]))

    def test_its_files(self):
        self.add("en", "two-maps", callouts("Two Maps"))
        self.run_import()
        made = self.info("two-maps")
        check_info(made)
        self.assertEqual({path.name for path in (self.packs / "two-maps").iterdir()},
                         {"info.json", "pack.json", "contents.md"})
        self.assertEqual((self.packs / "two-maps" / "contents.md").read_bytes(),
                         contents_md(made, callouts("Two Maps")).encode())

    def test_the_pack_is_what_pack_check_makes_of_it(self):
        self.add("en", "two-maps", callouts("Two Maps", fake="change"))
        self.run_import()
        self.assertEqual((self.packs / "two-maps" / "pack.json").read_bytes(),
                         marked(dump({**callouts("Two Maps", fake="change"), "changed": True}), self.info("two-maps")))


class Again(ImportCase):
    def setUp(self):
        super().setUp()
        self.add("en", "one-map", callouts("One Map"))
        self.add("en", "two-maps", callouts("Two Maps"))
        self.run_import()

    def test_nothing_changed_nothing_written(self):
        before = self.files()
        self.assertEqual(self.run_import(LATER), [])
        self.assertEqual(self.files(), before)

    def test_a_changed_file_is_a_new_version(self):
        before = self.files()
        self.add("en", "two-maps", callouts("Two Maps", "Form up at the gate"))
        self.assertEqual(self.run_import(LATER), ["two-maps: version 2"])
        made = self.info("two-maps")
        self.assertEqual((made["version"], made["added"], made["updated"]),
                         (2, "2026-12-26T09:00:00Z", "2027-01-05T09:00:00Z"))
        self.assertIn("Form up at the gate", (self.packs / "two-maps" / "contents.md").read_text(encoding="utf-8"))
        after = self.files()
        self.assertEqual({name for name in after if after[name] != before[name]},
                         {"two-maps/info.json", "two-maps/pack.json", "two-maps/contents.md"})

    def test_a_pack_without_a_mark_gets_one(self):
        file = self.packs / "two-maps" / "pack.json"
        file.write_bytes(dump(callouts("Two Maps")))
        self.assertEqual(self.run_import(LATER), ["two-maps: version 2"])
        self.assertEqual(file.read_bytes(), marked(dump(callouts("Two Maps")), self.info("two-maps")))
        self.assertEqual(self.run_import(LATER), [])

    def test_another_description_is_no_new_version(self):
        ABOUT["two-maps"] = ("Better words.", "first boss")
        self.assertEqual(self.run_import(LATER), ["two-maps: its description or tags"])
        made = self.info("two-maps")
        self.assertEqual((made["description"], made["version"], made["updated"]),
                         ("Better words.", 1, "2026-12-26T09:00:00Z"))
        self.assertIn("Better words.", (self.packs / "two-maps" / "contents.md").read_text(encoding="utf-8"))

    def stop_at(self, name):
        """An import that can't write this file, for example because another program has it open."""
        real = Path.write_bytes

        def write(path, data):
            if path.name == name:
                raise PermissionError("made up")
            return real(path, data)
        with mock.patch.object(Path, "write_bytes", write), self.assertRaises(PermissionError):
            self.run_import(LATER)

    def whole(self, pack_id, text):
        made, folder = self.info(pack_id), self.packs / pack_id
        data = json.loads((folder / "pack.json").read_bytes())
        self.assertIn(text, (folder / "contents.md").read_text(encoding="utf-8"))
        self.assertEqual((folder / "contents.md").read_bytes(), contents_md(made, data).encode())
        return made["version"]

    def test_the_next_run_finishes_one_that_stopped(self):
        for number, name in enumerate(("contents.md", "info.json", "pack.json")):
            with self.subTest(name):
                before = self.info("two-maps")["version"]
                self.add("en", "two-maps", callouts("Two Maps", f"Form up at gate {number}"))
                self.stop_at(name)
                self.run_import(LATER)
                self.assertGreater(self.whole("two-maps", f"gate {number}"), before)

    def test_the_next_run_finishes_a_new_pack(self):
        ABOUT["new-map"] = ("Callouts for a new map.", "a boss")
        self.add("en", "new-map", callouts("New Map"))
        for name in ("contents.md", "info.json", "pack.json"):
            with self.subTest(name):
                self.stop_at(name)
        self.assertEqual(self.run_import(LATER), ["new-map: version 1"])
        self.assertEqual(self.whole("new-map", "Form up"), 1)

    def test_the_next_run_finishes_another_description(self):
        ABOUT["two-maps"] = ("Better words.", "first boss")
        for name in ("contents.md", "info.json"):
            with self.subTest(name):
                self.stop_at(name)
        self.run_import(LATER)
        self.assertEqual(self.whole("two-maps", "Better words."), 1)


class Refused(ImportCase):
    def test_one_bad_pack_stops_them_all(self):
        self.add("en", "one-map", callouts("One Map"))
        self.add("en", "two-maps", callouts("Two Maps", fake="refuse"))
        self.refused("two-maps: Two Maps: refused at format 2")

    def test_a_pack_without_a_description(self):
        self.add("en", "three-maps", callouts("Three Maps"))
        self.refused("three-maps.*ABOUT")

    def test_a_file_name_of_another_language(self):
        self.add("de", "two-maps", callouts("Zwei Karten (DE)"))
        self.refused("two-maps.json.*_de")

    def test_a_folder_that_is_no_language_of_ours(self):
        self.add("xx", "two-maps_xx", callouts("Two Maps"))
        self.refused("xx")

    def test_an_empty_folder(self):
        self.source.mkdir()
        self.refused("no packs")

    def test_more_than_one_folder_in_it(self):
        both = pack(chains=[folder(name, chain("Meta", macro("Boss", line("x")))) for name in ("One", "Two")])
        self.add("en", "two-maps", both)
        self.refused("two-maps.*one folder")

    def test_a_retired_id(self):
        self.retire({"two-maps": "2026-12-25"})
        self.add("en", "two-maps", callouts("Two Maps"))
        self.refused("two-maps.*taken down")

    def test_a_players_pack_with_that_id_is_never_touched(self):
        (self.packs / "two-maps").mkdir()
        (self.packs / "two-maps" / "info.json").write_bytes(dump(info(id="two-maps")))
        (self.packs / "two-maps" / "pack.json").write_bytes(dump(callouts("A player's")))
        self.add("en", "two-maps", callouts("Two Maps"))
        self.refused("two-maps.*player")


class TheTable(unittest.TestCase):
    def test_every_entry_is_right(self):
        self.assertEqual(len(ABOUT), 12)
        for pack_id, (description, tags) in ABOUT.items():
            with self.subTest(pack_id):
                self.assertTrue(valid_id(pack_id) and valid_id(f"{pack_id}-de"))
                self.assertEqual(clean_line(description, "description", *DESCRIPTION_LENGTH), description)
                self.assertEqual(", ".join(clean_tags(tags)), tags)


class Command(ImportCase):
    def run_main(self, *arguments):
        out = io.StringIO()
        with mock.patch.object(import_official, "ROOT", self.packs.parent), contextlib.redirect_stdout(out), \
                mock.patch.object(import_official, "_command", return_value=FAKE):
            return import_official.main(list(arguments)), out.getvalue()

    def test_fine(self):
        self.add("en", "two-maps", callouts("Two Maps"))
        code, text = self.run_main(str(self.source), "--exe", "PackCheck.exe")
        self.assertEqual(code, 0)
        self.assertIn("two-maps: version 1", text)
        self.assertIn("1 changed", text)

    def test_refused(self):
        self.add("en", "two-maps", callouts("Two Maps", fake="refuse"))
        code, text = self.run_main(str(self.source), "--exe", "PackCheck.exe")
        self.assertEqual(code, 1)
        self.assertNotIn("\n::error::", "\n" + text)


if __name__ == "__main__":
    unittest.main()
