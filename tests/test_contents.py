# SPDX-License-Identifier: LGPL-3.0-only
import re
import time
import unittest

from support import SAMPLE, chain, folder, info, line, macro, pack
from contents import contents_md, md_block, md_code, points


def pack_with(message, channel="say", **fields):
    return pack([macro("Hello", line(message, channel, **fields))])


def kinds(message, **fields):
    return [point["kind"] for point in points(pack_with(message, **fields), [])]


def outside_blocks(text):
    """The lines of a Markdown text that no fence covers, read the way GitHub reads fences."""
    left, fence = [], None
    for one in text.split("\n"):
        run = re.match(r"(`{3,})[^`]*$", one)
        if fence is None and run:
            fence = run.group(1)
        elif fence is None:
            left.append(one)
        elif one.strip("` ") == "" and len(one.strip()) >= len(fence):
            fence = None
    assert fence is None, "a fence is still open at the end"
    return "\n".join(left)


class SafeMarkdown(unittest.TestCase):
    def test_code(self):
        self.assertEqual(md_code("a`b\n@me"), "``a`b @me``")
        self.assertEqual(md_code("plain"), "`plain`")
        self.assertEqual(md_code("a```b"), "````a```b````")

    def test_code_with_backticks_at_its_ends(self):
        self.assertEqual(md_code("`a`"), "`` `a` ``")
        self.assertEqual(md_code("`"), "`` ` ``")

    def test_code_is_never_empty(self):  # two backticks alone would open a code span
        self.assertEqual(md_code(""), "` `")
        self.assertEqual(md_code(" \n "), "` `")

    def test_code_shows_hidden_characters(self):
        self.assertEqual(md_code("a\u202eb"), "`a<U+202E>b`")

    def test_block(self):
        self.assertTrue(md_block("x\n````\ny").startswith("`````"))
        self.assertEqual(md_block("x"), "```\nx\n```")
        self.assertEqual(outside_blocks(md_block("```\n@me\n~~~\n`````` ")), "")

    def test_block_shows_hidden_characters_but_keeps_lines(self):
        self.assertEqual(md_block("a\u200b\nb\rc\u2028d"), "```\na<U+200B>\nb<U+000D>c<U+2028>d\n```")


class Points(unittest.TestCase):
    def test_web_addresses(self):
        for text in ("see https://x.y", "discord.gg/abc", "www.x", "HTTP://X", "Twitch.TV", "t.co/abc",
                     "my.site.example/x", "café.com", "团队.com", "goldshop.pl", "x.it", "ｗｗｗ．ｘ.ｃｏｍ"):
            self.assertEqual(kinds(text), ["web"], text)

    def test_account_names(self):
        for text in ("ask Some Name.1234", "Player1.1234", "Équipe.1234!", "团队.1234"):
            self.assertEqual(kinds(text), ["account"], text)
        for text in ("1.1234", "Name.123", "Name.12345", "Name. 1234"):
            self.assertEqual(kinds(text), [], text)

    def test_commands(self):
        self.assertEqual(kinds("/dance"), ["command"])
        self.assertEqual(kinds("  /w Some Name hi"), ["command"])
        self.assertEqual(kinds("and/or"), [])

    def test_broadcasts(self):
        self.assertEqual(kinds("Stack", channel="squad", squad_broadcast=True), ["broadcast"])
        self.assertEqual(kinds("Stack", channel="squad", squad_broadcast=False), [])

    def test_hidden_characters(self):
        for text in ("a\u202eb", "a\u200bb", "a\nb", "a\u2028b"):
            self.assertEqual(kinds(text), ["hidden"], ascii(text))

    def test_ordinary_text_has_none(self):
        for text in ("Stack on tag. Go!", "e.g. this one", "1.5/2 done", "Go N/E.", "Wait...then go", ""):
            self.assertEqual(kinds(text), [], text)

    def test_several_at_once(self):
        self.assertEqual(kinds("/say www.x by Some Name.1234\u200b"), ["web", "account", "hidden", "command"])

    def test_notes_and_where_they_are(self):
        made = pack([folder("A", macro("B", line("hi"), note="Call it early\nand twice"))],
                    [chain("C", macro("D"), chain_note="Ask Some Name.1234")])
        self.assertEqual(points(made, []), [
            {"kind": "note", "where": "A > B, note", "text": "Call it early\nand twice"},
            {"kind": "note", "where": "C, note", "text": "Ask Some Name.1234"},
            {"kind": "account", "where": "C, note", "text": "Ask Some Name.1234"}])

    def test_names_and_whisper_names_are_searched(self):
        made = pack([folder("www.x", macro("Some Name.1234", line(
            "hi", "whisper", whisper_to="{map} Other.1234")))])
        self.assertEqual([(p["kind"], p["where"]) for p in points(made, [])], [
            ("web", "www.x"), ("account", "www.x > Some Name.1234"),
            ("account", "www.x > Some Name.1234, line 1")])

    def test_line_numbers(self):
        made = pack([macro("A", line("hi"), line("/dance"))])
        self.assertEqual(points(made, [])[0], {"kind": "command", "where": "A, line 2", "text": "/dance"})

    def test_pack_checks_points_come_first(self):
        first = {"kind": "advanced", "where": "A", "text": "Cooldown"}
        self.assertEqual([p["kind"] for p in points(pack_with("/x"), [first])], ["advanced", "command"])

    def test_many_points_of_one_kind_dont_bury_another(self):
        made = pack([macro("A", *[line("/x")] * 5000, line("Some Name.1234"))])
        found = points(made, [{"kind": "command", "where": "PackCheck's", "text": "x"}])
        self.assertEqual(len(found), 1 + 100 + 1 + 1)
        self.assertEqual(found[-2], {"kind": "account", "where": "A, line 5001", "text": "Some Name.1234"})
        self.assertEqual(found[-1], {"kind": "command", "where": "The whole pack", "text": "...and 4900 more."})

    def test_crafted_messages_take_no_time(self):
        for part in ("a.", "a", "a-", "1", "a1.", "/", "w", ".aa", "a.com-"):
            started = time.perf_counter()
            kinds((part * 100_000)[:100_000])
            self.assertLess(time.perf_counter() - started, 1, part)


class Contents(unittest.TestCase):
    EVERYTHING = pack(
        [folder("Folder one", macro(
            "Macro one", line("First message"), line("Second", "squad", squad_broadcast=True),
            line("Third", "whisper", whisper_to="{target}"), line("Fourth", "whisper", whisper_to=""),
            note="Note line 1\nNote line 2", map_ids=[15, 50], game_modes=["wvw"], cooldown_sec=5,
            random_line=True))],
        [chain("Chain one", macro("Step one", line("Fifth", "map")), chain_note="Chain note", map_ids=[1422])],
        [macro("Timed one", line("Sixth"), schedule={"kind": "every", "every_min": 5})])

    def test_everything_is_in_it_in_order(self):
        text, at = contents_md(info(), self.EVERYTHING), 0
        for part in ("Folder one", "Macro one", "15, 50", "wvw", "5 s", "at random", "Note line 1", "Note line 2",
                     "[Say] First message", "[Squad broadcast] Second", "[Whisper to {target}] Third",
                     "[Whisper] Fourth", "Chain one", "1422", "Chain note", "Step one", "[Map] Fifth",
                     "Timed one", '"every_min": 5', "Sixth"):
            found = text.find(part, at)
            self.assertGreaterEqual(found, 0, part)
            at = found

    def test_how_it_looks(self):
        self.assertEqual(contents_md(info(), SAMPLE), """\
# `Library test`

`Two callouts to try the library.`

By `Some Player`. Metas and world bosses, English. Version 1.

## Chains

```
Folder: Test
  Chain: Meta (maps: 1422)
    Macro: Formup
      [Map] Form up at the camp
    Macro: Boss
      [Squad] Stack on tag
```
""")

    def test_players_text_is_only_in_code(self):
        nasty = "```\n@everyone <b>x</b> [a](http://b) `"
        made = pack([folder(nasty, macro(nasty, line(nasty, "whisper", whisper_to=nasty), note=nasty))],
                    [chain(nasty, chain_note=nasty)])
        text = contents_md(info(name="`@everyone` <b>", description="``` @everyone", author="`@me"), made)
        left = re.sub(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", "", outside_blocks(text))
        for part in ("@", "<", "http", "`"):
            self.assertNotIn(part, left)

    def test_a_message_cant_pose_as_another_line(self):
        text = contents_md(info(), pack_with("hi\n    Macro: Harmless"))
        self.assertIn("hi<U+000A>    Macro: Harmless", text)

    def test_a_note_cant_pose_as_a_macro(self):
        text = contents_md(info(), pack([macro("A", note="x\nMacro: Harmless")]))
        self.assertIn("  Note: x\n  Note: Macro: Harmless\n", text)

    def test_hidden_characters_are_shown(self):
        self.assertIn("a<U+202E>b", contents_md(info(), pack_with("a\u202eb")))
        contents_md(info(), pack_with("\ud800")).encode()  # half a character can't be written as it is


if __name__ == "__main__":
    unittest.main()
