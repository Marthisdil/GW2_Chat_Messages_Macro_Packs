# SPDX-License-Identifier: LGPL-3.0-only
"""What can be checked of the website without a browser. tests/site/ has the tests of its search."""
import json
import re
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from support import ROOT, SAMPLES
from build_site import build_local
from packlib import LANGUAGES, TYPES

SITE = ROOT / "site"
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
          "base-uri 'none'; form-action 'none'")


def read(name):
    return (SITE / name).read_text(encoding="utf-8")


class TheSite(unittest.TestCase):
    def test_a_packs_text_is_never_markup(self):
        for path in SITE.iterdir():
            text = path.read_text(encoding="utf-8")
            for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser", "srcdoc",
                         "createContextualFragment", "setHTML", "eval(", "Function(", "javascript:"):
                with self.subTest(path.name, word=word):
                    self.assertNotIn(word, text)

    def test_a_new_list_never_comes_with_old_messages(self):
        """GitHub lets a browser use its copy for 10 minutes. Then the list says version 2 and the messages are 1's."""
        loads = re.findall(r"\bfetch\([^;]*;", read("app.js"))
        self.assertTrue(loads)
        for load in loads:
            self.assertIn('cache: "no-cache"', load)

    def test_the_policy(self):
        page = read("index.html")
        self.assertIn(f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">', page)
        self.assertLess(page.index("Content-Security-Policy"), page.index("<link"))
        self.assertNotRegex(page, r"<style|\sstyle=|\son[a-z]+=|<script(?![^>]*\ssrc=)")

    def test_nothing_from_elsewhere(self):
        for tag in re.findall(r"<(?:script|link|img)\b[^>]*>", read("index.html")):
            for address in re.findall(r'(?:src|href)="([^"]*)"', tag):
                self.assertTrue((SITE / address).is_file(), address)
        self.assertNotRegex(read("style.css"), r"url\(|@import")
        for name in ("app.js", "search.js"):
            for address in re.findall(r"https?://[^\s\"'`]+", read(name)):
                self.assertTrue(address.startswith("https://github.com/Marthisdil/"), address)

    def test_the_same_types_and_languages(self):
        for name, there in (("TYPES", TYPES), ("LANGUAGES", LANGUAGES)):
            found = re.search(rf"export const {name} = (\{{.*?\}});", read("search.js"), re.DOTALL)
            self.assertEqual(list(json.loads(found[1]).items()), list(there.items()))

    def test_arenanets_notice(self):
        page = " ".join(read("index.html").split())
        self.assertIn("It isn't made, approved or endorsed by ArenaNet or NCSOFT.", page)

    def test_the_samples(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "_site"
            with unittest.mock.patch("build_site.fetch", side_effect=TimeoutError):
                build_local(SAMPLES / "packs", SITE, out)
            names = [pack["name"] for pack in json.loads((out / "packs.json").read_bytes())["packs"]]
        self.assertIn("<img src=x onerror=alert(1)>", names)


if __name__ == "__main__":
    unittest.main()
