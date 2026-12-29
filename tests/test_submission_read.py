# SPDX-License-Identifier: LGPL-3.0-only
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, SAMPLE, SAMPLES, chain, folder, line, macro, pack
from fake_api import FakeApi
from check_packs import load_pin
from local_server import LocalServer
from github_api import ApiError
from packlib import dump
from submission import origins, read

FAKE = [sys.executable, str(ROOT / "tests" / "fake_pack_check.py")]
GOOD = (SAMPLES / "issue_share.md").read_text(encoding="utf-8")
FILE = "[end.json](https://github.com/user-attachments/files/123/end.json)"
PATH = "/user-attachments/files/123/end.json"


class Read(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "out"
        self.server, self.api = LocalServer(self), FakeApi()
        self.api.add_issue(7, GOOD)
        self.file(SAMPLE)

    def file(self, value):
        self.server.answers[PATH] = (200, {}, value if isinstance(value, bytes) else dump(value))

    def read(self):
        read(self.api, 7, FAKE, self.out)
        result = json.loads((self.out / "result.json").read_bytes())
        self.assertEqual(set(result), {"issue", "ok", "errors", "cleaned", "points", "fields"})
        self.assertEqual((self.out / "pack.json").exists(), result["ok"])
        self.assertEqual(result["ok"], not result["errors"])
        return result

    def test_a_good_one(self):
        result = self.read()
        self.assertEqual((result["issue"], result["ok"], result["errors"]), (7, True, []))
        self.assertEqual(result["fields"]["name"], "Dragon's End: fast run")
        self.assertNotIn("file_url", result["fields"])
        self.assertEqual((self.out / "pack.json").read_bytes(), dump(SAMPLE))

    def with_code(self, text):
        body = GOOD.replace("### Share code\n\n```text\n\n```", f"### Share code\n\n```text\n{text}\n```")
        self.api.add_issue(7, body.replace(FILE, "_No response_"))

    def test_a_code(self):
        sent = {**SAMPLE, "pack": {"id": "end-of-dragons", "version": 1, "name": "x", "author": "y"}}
        self.file(sent)
        from_file, pack_from_file = self.read(), (self.out / "pack.json").read_bytes()
        self.server.seen.clear()
        self.with_code("CHATMSG1:" + base64.b64encode(dump(sent)).decode())
        self.assertEqual(self.read(), from_file)
        self.assertEqual((self.out / "pack.json").read_bytes(), pack_from_file)
        self.assertEqual(self.server.seen, [])

    def test_a_damaged_code(self):
        self.with_code("CHATMSG1:e30")
        result = self.read()
        self.assertEqual((result["ok"], len(result["errors"])), (False, 1))
        self.assertIn("damaged", result["errors"][0])
        self.assertEqual(self.server.seen, [])

    def test_a_code_that_holds_something_else(self):
        self.with_code("CHATMSG1:" + base64.b64encode(dump({"fake": "refuse"})).decode())
        self.assertIn("refused at format", self.read()["errors"][0])

    def test_points_and_what_was_cleaned(self):
        self.file({**pack(chains=[chain("Meta", macro("Hi", line("/dance")))]), "fake_cleaned": ["Hotkeys"],
                   "fake_points": [{"kind": "advanced", "where": "Meta", "text": "x"}]})
        result = self.read()
        self.assertEqual([point["kind"] for point in result["points"]], ["advanced", "command"])
        self.assertEqual(result["cleaned"], ["Hotkeys"])

    def test_a_file_made_from_another_pack(self):
        self.file({**SAMPLE, "pack": {"id": "end-of-dragons", "version": 1, "name": "x", "author": "y"}})
        self.assertEqual(self.read()["points"][0],
                         {"kind": "origin", "where": "", "text": "The file came from the pack end-of-dragons"})

    def test_a_folder_that_came_from_another_pack(self):
        """The addon will keep the mark on the folder that it imports, and in an export of it."""
        def marked_folder(pack_id):
            return folder(pack_id, chain("Meta", macro("Hi", line("Hi"))), pack={"id": pack_id, "version": 1})
        self.file(pack(chains=[marked_folder(name) for name in ("end-of-dragons", "core-tyria", "core-tyria")]))
        self.assertEqual([point["text"] for point in self.read()["points"] if point["kind"] == "origin"],
                         ["The file came from the pack end-of-dragons", "The file came from the pack core-tyria"])

    def test_the_marks_of_every_section(self):
        for section in ("root", "chains", "scheduled"):
            self.assertEqual(origins(dump({section: {"children": [{"pack": {"id": "core-tyria"}}]}})), ["core-tyria"])

    def test_very_many_marks(self):
        found = origins(dump({"root": {"children": [{"pack": {"id": f"pack-{number}"}} for number in range(3000)]}}))
        self.assertEqual(found, [f"pack-{number}" for number in range(10)])

    def test_a_new_version_of_the_same_pack(self):
        self.api.add_issue(7, GOOD.replace("_No response_", "end-of-dragons", 1))
        self.file({**SAMPLE, "pack": {"id": "end-of-dragons", "version": 1, "name": "x", "author": "y"}})
        self.assertNotIn("origin", [point["kind"] for point in self.read()["points"]])

    def test_a_mark_that_is_none(self):
        for mark in (5, None, [], {}, {"id": 5}, {"id": "../x"}, {"id": "<b>@everyone"}, {"id": "a" * 100}):
            with self.subTest(mark):
                self.file({**SAMPLE, "pack": mark})
                self.assertNotIn("origin", [point["kind"] for point in self.read()["points"]])

    def test_a_file_that_python_cannot_read(self):
        for data in (b'{"pack": ' + b"9" * 5000 + b"}", b"[" * 100_000, b"\xff", b"[]", b'{"root": 5}',
                     b'{"chains": {"children": 5}}', b'{"root": {"children": [5, {"pack": 5}, {"pack": {"id": []}}]}}'):
            self.assertEqual(origins(data), [])

    def test_refused_by_pack_check(self):
        self.file({"fake": "refuse"})
        result = self.read()
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn(f"Dragon's End: fast run: refused at format {load_pin()['max_format']}", result["errors"][0])
        self.assertEqual(result["fields"]["type"], "metas")

    def test_a_check_that_could_not_run_answers_nothing(self):
        self.file({"fake": "crash"})
        with self.assertRaisesRegex(RuntimeError, "made up"):
            self.read()
        self.assertFalse((self.out / "result.json").exists())

    def test_not_the_form(self):
        self.api.add_issue(7, "hello")
        result = self.read()
        self.assertIn("use the form", result["errors"][0])
        self.assertEqual(result["fields"], {})
        self.assertEqual(self.server.seen, [])

    def test_an_issue_without_text(self):
        self.api.add_issue(7, None)
        self.assertFalse(self.read()["ok"])

    def test_a_file_over_1_mb(self):
        self.file(b" " * (1024 * 1024 + 1))
        self.assertIn("too big", self.read()["errors"][0])

    def test_a_file_that_is_gone(self):
        self.server.answers.clear()
        self.assertFalse(self.read()["ok"])

    def test_github_being_down_answers_nothing(self):
        self.server.answers[PATH] = (503, {}, b"")
        with self.assertRaises(ApiError):
            self.read()
        self.assertFalse((self.out / "result.json").exists())

    def test_too_many_names(self):
        def names(size):  # {"library":["aaa..."]} is 16 bytes and the name
            return pack([macro("é" * ((size - 16) // 2), line("Hi"))])
        self.file(names(32 * 1024))
        self.assertTrue(self.read()["ok"])
        self.file(names(32 * 1024 + 2))
        self.assertIn("names", self.read()["errors"][0])

    def test_nothing_is_left_of_an_earlier_run(self):
        self.read()
        self.file({"fake": "refuse"})
        self.assertFalse(self.read()["ok"])
        self.file({"fake": "crash"})
        with self.assertRaises(RuntimeError):
            self.read()
        self.assertEqual(list(self.out.iterdir()), [])

    def test_only_an_open_submission(self):
        for change in ({"labels": ["report"]}, {"state": "closed"}, {"pull_request": {}}):
            with self.subTest(change):
                self.api.add_issue(7, GOOD, **change)
                with self.assertRaisesRegex(RuntimeError, "Issue 7"):
                    self.read()
        self.assertEqual(self.server.seen, [])


if __name__ == "__main__":
    unittest.main()
