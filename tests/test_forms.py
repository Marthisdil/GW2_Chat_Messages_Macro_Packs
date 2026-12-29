# SPDX-License-Identifier: LGPL-3.0-only
import re
import time
import unittest

from support import ROOT, SAMPLES
from forms import SHARE, parse, share_fields
from packlib import LANGUAGES, TYPES, PackError

GOOD = (SAMPLES / "issue_share.md").read_text(encoding="utf-8")
CODE = "CHATMSG1:e30="
NO_CODE = "### Share code\n\n```text\n\n```"
FILE = "[end.json](https://github.com/user-attachments/files/123/end.json)"


def changed(old, new):
    assert GOOD.count(old) == 1, old
    return GOOD.replace(old, new)


class Parse(unittest.TestCase):
    def test_values(self):
        self.assertEqual(parse("### A\n\nx\ny\n\n### B\n\n_No response_\n", ["A", "B"]), {"A": "x\ny", "B": ""})

    def test_other_headings_belong_to_the_value(self):
        self.assertEqual(parse("### A\n\n### C\n\n### B\n\nz", ["A", "B"]), {"A": "### C", "B": "z"})

    def test_not_the_form(self):
        for bad in ("", None, "hello", "### A\n\nx", "### B\n\nx\n\n### A\n\ny", "### A\n\nx\n\n### A\n\ny\n\n### B\n\nz",
                    "hello\n\n### A\n\nx\n\n### B\n\ny", "## A\n\nx\n\n### B\n\ny"):
            with self.subTest(bad), self.assertRaisesRegex(PackError, "use the form"):
                parse(bad, ["A", "B"])
        with self.assertRaisesRegex(PackError, "with \"Some form\""):
            parse("", ["A"], "Some form")


class ShareFields(unittest.TestCase):
    def refused(self, body, why=""):
        with self.assertRaisesRegex(PackError, why) as caught:
            share_fields(body)
        self.assertNotIn("@", str(caught.exception))

    def test_good(self):
        self.assertEqual(share_fields(GOOD), {
            "name": "Dragon's End: fast run",
            "description": "Callouts for a fast Dragon's End, one chain from the camp to Soo-Won.",
            "type": "metas", "language": "en", "tags": ["meta", "jade sea", "soo-won"], "author": "Some Player",
            "machine_translated": False, "update_of": "", "code": "",
            "file_url": "https://github.com/user-attachments/files/123/end.json"})

    def test_windows_line_breaks(self):
        self.assertEqual(share_fields(GOOD.replace("\n", "\r\n")), share_fields(GOOD))

    def test_optional_fields(self):
        self.assertEqual(share_fields(changed("Meta, Jade Sea, soo-won", "_No response_"))["tags"], [])
        self.assertTrue(share_fields(changed("[ ] The texts", "[x] The texts"))["machine_translated"])
        after = "### New version of a pack\n\n"
        for typed in ("end-of-dragons", " End-of-Dragons "):
            body = changed(after + "_No response_", after + typed)
            self.assertEqual(share_fields(body)["update_of"], "end-of-dragons")

    def test_update_of_something_that_cant_be_an_id(self):
        after = "### New version of a pack\n\n"
        self.refused(changed(after + "_No response_", after + "../@x"), "New version")

    def with_code(self, text, file="_No response_"):
        return changed(NO_CODE, f"### Share code\n\n{text}").replace(FILE, file)

    def test_a_code(self):
        for text in (f"```text\n{CODE}\n```", f"```\n{CODE}\n```", CODE):
            with self.subTest(text):
                fields = share_fields(self.with_code(text))
                self.assertEqual((fields["code"], fields["file_url"]), (CODE, ""))

    def test_a_code_in_lines(self):
        self.assertEqual(share_fields(self.with_code("```text\nCHATMSG1:\n\ne30=\n```"))["code"], "CHATMSG1:\n\ne30=")

    def test_a_fence_that_was_pasted_stays(self):  # the code is then refused, not guessed
        self.assertEqual(share_fields(self.with_code(f"```text\n```\n{CODE}\n```\n```"))["code"], f"```\n{CODE}\n```")

    def test_no_code(self):
        for empty in ("_No response_", "", "```text\n\n```", "```text\n```", "```\n```", "```text\n_No response_\n```"):
            with self.subTest(empty):
                fields = share_fields(self.with_code(empty, FILE))
                self.assertEqual((fields["code"], fields["file_url"][-8:]), ("", "end.json"))
                self.refused(self.with_code(empty), "missing")

    def test_a_code_and_a_file(self):
        self.refused(self.with_code(f"```text\n{CODE}\n```", FILE), "not both")

    def test_file_names(self):
        for name in ("end.json", "My%20pack.json", "end.(2).json", "a+b_c-d.json"):
            url = "https://github.com/user-attachments/files/9/" + name
            self.assertEqual(share_fields(changed(FILE, f"[x (2)]({url})"))["file_url"], url)
            self.assertEqual(share_fields(changed(FILE, url))["file_url"], url)

    def test_long_file_name_in_another_script(self):
        url = "https://github.com/user-attachments/files/9/" + "%E5%9B%A2" * 60 + ".json"
        self.assertEqual(share_fields(changed(FILE, f"[x]({url})"))["file_url"], url)

    def test_file_refused(self):
        other = "[b.json](https://github.com/user-attachments/files/124/b.json)"
        for why, bad in (
                ("missing", "_No response_"), ("one file", f"{FILE}\n{other}"), ("one file", f"{FILE} {other}"),
                ("one file", f"{FILE}{other}"),
                ("upload", "[end.json](https://example.com/user-attachments/files/123/end.json)"),
                ("upload", "[end.json](http://github.com/user-attachments/files/123/end.json)"),
                ("upload", "[end.json](https://github.com/user-attachments/files/123/../../x.json)"),
                ("upload", "[end.json](https://github.com/user-attachments/files/abc/end.json)"),
                ("upload", "[end.json](https://github.com/user-attachments/files/123/end.json?x=1)"),
                ("upload", "[end.json](https://github.com@evil.example/user-attachments/files/123/end.json)"),
                ("upload", "end.json")):
            with self.subTest(bad):
                self.refused(changed(FILE, bad), why)

    def test_crafted_values_take_no_time(self):  # an issue holds up to 65,536 characters
        many_tags = ",".join(f"{number:x}" for number in range(13_000))
        for old, new in ((FILE, "[" + "](" * 30_000), (FILE, "[](" * 20_000), ("Meta, Jade Sea, soo-won", many_tags),
                         (NO_CODE, "### Share code\n\n" + "```text\n" * 7_000)):
            started = time.perf_counter()
            self.refused(changed(old, new))
            self.assertLess(time.perf_counter() - started, 0.5, new[:9])

    def test_choices_must_be_the_forms(self):
        self.refused(changed("\nMetas and world bosses\n", "\nMetas\n"), "Type")
        self.refused(changed("\nMetas and world bosses\n", "\nmetas\n"), "Type")
        self.refused(changed("\nEnglish\n", "\n_No response_\n"), "Language")

    def test_headings(self):
        self.refused(changed("### Tags\n", ""), "use the form")
        self.refused(changed("Some Player", "### Tags"), "use the form")

    def test_ticks(self):
        self.refused(changed("[x] I made", "[ ] I made"), "tick")
        self.refused(changed("- [x] I made this pack, or I may share it.\n", ""), "use the form")
        self.refused(changed("under CC BY 4.0", "under no licence"), "use the form")
        self.refused(changed("- [ ] The texts are machine-translated.", "yes"), "use the form")

    def test_texts_follow_the_packs_rules(self):
        self.refused(changed("Dragon's End: fast run", "ab"), "name")
        self.refused(changed("Dragon's End: fast run", "Dragon\u202es End"), "name")
        self.refused(changed("Some Player", "_No response_"), "credit")
        self.refused(changed("Callouts for a fast", "a" * 300), "description")
        self.refused(changed("Meta, Jade Sea, soo-won", "a" * 31), "tag")


class TheFormItself(unittest.TestCase):
    """The form and the script must have the same texts, or no submission would ever be read."""

    def setUp(self):
        self.form = (ROOT / ".github" / "ISSUE_TEMPLATE" / "share-a-pack.yml").read_text(encoding="utf-8")

    def values(self, pattern):
        return [value.strip().strip('"') for value in re.findall(pattern, self.form, re.MULTILINE)]

    def test_labels(self):
        self.assertEqual(self.values(r"^      label: (.*)$"), list(SHARE.values()))
        self.assertEqual(self.values(r"^    id: (.*)$"), list(SHARE))

    def test_a_code_or_a_file(self):  # so GitHub can't insist on one, and has to leave the code as it is
        fields = {part.split("\n")[0]: part for part in self.form.split("    id: ")}
        self.assertIn("      render: text\n", fields["code"])
        for field in ("code", "file"):
            self.assertIn("      required: false\n", fields[field])

    def test_choices(self):
        self.assertEqual(self.values(r"^        - (?!label:)(.*)$"), [*TYPES.values(), *LANGUAGES.values()])

    def test_ticks_are_the_samples(self):
        ticks = self.values(r"^        - label: (.*)$")
        self.assertEqual(ticks, re.findall(r"^- \[.\] (.*)$", GOOD, re.MULTILINE))
        self.assertEqual(self.form.count("          required: true"), 3)


if __name__ == "__main__":
    unittest.main()
