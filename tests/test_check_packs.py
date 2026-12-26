# SPDX-License-Identifier: LGPL-3.0-only
import re
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, SAMPLE, info
from check_packs import check_packs, for_log, load_pin
from packlib import dump, marked

FAKE = [sys.executable, str(ROOT / "tests" / "fake_pack_check.py")]


class CheckPacks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.packs = Path(temp.name) / "packs"
        self.packs.mkdir()
        (self.packs / "retired.json").write_text("{}")

    def add(self, pack_id, pack=SAMPLE, **changes):
        folder = self.packs / pack_id
        folder.mkdir()
        made = info(id=pack_id, **changes)
        (folder / "pack.json").write_bytes(marked(dump(pack), made))
        (folder / "info.json").write_bytes(dump(made))
        return folder

    def problems(self):
        return check_packs(FAKE, self.packs, 2)

    def test_no_packs(self):
        self.assertEqual(self.problems(), [])

    def test_good_packs(self):
        self.add("library-test")
        self.add("equipe", name="Équipe 团队")
        self.assertEqual(self.problems(), [])

    def test_a_refused_pack_says_why(self):
        self.add("library-test", {"fake": "refuse"})
        self.assertEqual(len(self.problems()), 1)
        self.assertIn("library-test: Library test: refused at format 2", self.problems()[0])

    def test_a_pack_that_would_be_cleaned(self):
        self.add("library-test", {"fake": "change"})
        self.assertIn("library-test: pack.json isn't the file PackCheck makes", self.problems()[0])

    def test_a_mark_that_is_not_its_own(self):
        folder, own = self.add("library-test", version=2), info(version=2)
        for wrong in (dump(SAMPLE), *(marked(dump(SAMPLE), {**own, **change}) for change in (
                {"version": 1}, {"id": "other-pack"}, {"name": "Other"}, {"author": "Somebody"}))):
            with self.subTest(wrong[-120:]):
                (folder / "pack.json").write_bytes(wrong)
                self.assertEqual(len(self.problems()), 1)
                self.assertIn("pack.json isn't the file PackCheck makes", self.problems()[0])

    def test_other_white_space(self):
        file = self.add("library-test") / "pack.json"
        file.write_bytes(file.read_bytes() + b" ")
        self.assertIn("pack.json isn't the file PackCheck makes", self.problems()[0])

    def test_a_check_that_could_not_run_is_no_answer(self):
        self.add("library-test", {"fake": "crash"})
        with self.assertRaisesRegex(RuntimeError, "made up"):
            self.problems()

    def test_info_that_is_not_right(self):
        self.add("library-test", version=0)
        self.assertEqual(len(self.problems()), 1)

    def test_info_that_is_not_json(self):
        (self.add("library-test") / "info.json").write_text("{")
        self.assertEqual(len(self.problems()), 1)

    def test_an_id_that_is_not_the_folder(self):
        self.add("library-test").rename(self.packs / "other-name")
        self.assertIn("other-name: info.json has another id", self.problems()[0])

    def test_a_missing_file(self):
        (self.add("library-test") / "pack.json").unlink()
        self.assertIn("library-test: pack.json is missing", self.problems()[0])

    def test_every_pack_is_checked(self):
        self.add("a-pack", {"fake": "refuse"})
        self.add("b-pack", {"fake": "refuse"})
        self.assertEqual(len(self.problems()), 2)

    def test_the_rules_for_official_packs(self):
        self.add("good-pack", official=True)
        self.assertEqual(self.problems(), [])
        self.add("bad-pack", official=True)
        self.assertEqual(len(self.problems()), 1)
        self.assertIn("bad-pack good-pack", self.problems()[0])

    def test_a_broken_pack_beside_an_official_one_is_named(self):
        self.add("good-pack", official=True)
        (self.add("library-test") / "info.json").write_text("{")
        self.assertEqual(self.problems(), ["library-test: info.json isn't JSON"])


class TheLog(unittest.TestCase):
    """GitHub acts on "::" at the start of a line in a log, and on "##[" anywhere in it."""

    def test_text_from_a_pack_is_no_command(self):
        for text in ("::error::x", "a\n::add-mask::e", "a\r::error::x", "a ##[error]x", "\u2028::error::x"):
            shown = for_log(text)
            self.assertEqual(len(shown.splitlines()), 1)
            self.assertFalse(shown.lstrip().startswith("::"))
            self.assertNotIn("##[", shown)

    def test_plain_text_stays_readable(self):
        self.assertEqual(for_log("end-of-dragons: too long"), "- end-of-dragons: too long")


class ThePin(unittest.TestCase):
    def test_the_real_one(self):
        pin = load_pin()
        self.assertEqual(set(pin), {"commit", "max_format"})
        self.assertRegex(pin["commit"], re.compile(r"\A[0-9a-f]{40}\Z"))
        self.assertIs(type(pin["max_format"]), int)
        self.assertGreaterEqual(pin["max_format"], 1)


if __name__ == "__main__":
    unittest.main()
