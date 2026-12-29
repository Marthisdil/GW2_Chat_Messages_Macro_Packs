# Macro pack library for Chat Messages

Chain and macro packs for [Chat Messages](https://github.com/Marthisdil/GW2_Chat_Messages), my addon
for Guild Wars 2. Players share their packs here, and everyone can use them: callouts for metas, raids
and WvW, and also guild messages, roleplay, jokes and greetings.

## Get a pack

The packs are on the library's website, <https://marthisdil.github.io/GW2_Chat_Messages_Macro_Packs/>.
You can search them there by name, map, event, boss or macro, read every message and download the file.
You then import the file in the game, in the addon's library window. The addon shows you what's in it
before anything is added, and a pack never sends anything by itself.

Packs marked **Official** are my own: callouts for metas, world bosses and other big events, in English,
German, French and Spanish. All but the English ones are machine-translated.

## Share a pack

You need a GitHub account, but no git.

1. In the game, open the Chat Messages library and right-click a folder, chain or macro > **Export** >
   **Copy share code**.
2. Open the form
   [Share a pack](https://github.com/Marthisdil/GW2_Chat_Messages_Macro_Packs/issues/new?template=share-a-pack.yml),
   fill it in and paste the code under **Share code**.
3. A check answers in a comment. If something is wrong, edit your issue and it checks again.
4. I, or someone who helps me, read the pack. Once it's approved, it's published and your issue gets
   the link.

**Send the file instead** when the pack is too big for a code, or when you want your notes in it: the
code leaves them out. Choose **Save as a .json file** in the same menu, and drag the file into the form.
Use the code or the file, not both.

**Everything you send is public at once, the code or the file too**, even if the pack isn't accepted.
Take out anything private first, above all other players' names. Notes in a file stay in the pack;
hotkeys and link files are taken out.

**A new version:** use the same form from the same GitHub account, and fill in the pack's id under
**New version of a pack**. Nobody else can update your pack with the form. If something in it needs
fixing, I'll write to you on the issue you sent it with.

## Rate a pack

You need a GitHub account. Choose the pack on
[the website](https://marthisdil.github.io/GW2_Chat_Messages_Macro_Packs/) and click **Rate this pack**. The
form already has the pack's id: give it 1 to 5 (5 is the best), write a comment if you like, and send it.

- **Everyone can read your rating and your comment.** Write about the pack only, not about other players.
- Your issue is closed by itself, and the website shows the new average a few minutes later. If something
  was wrong, a comment says what: edit your issue, and it's read again.
- You have one vote for each pack. To change it, edit your issue or send the form again: the newest one
  counts.
- You can't rate a pack that you shared yourself.

## Report a pack

Is there a mistake in a pack, or does one break the rules? Use the form
[Report a pack](https://github.com/Marthisdil/GW2_Chat_Messages_Macro_Packs/issues/new?template=report-a-pack.yml).

**To have your own pack taken down,** use the same form, from the GitHub account you sent the pack with.
The pack is then no longer on the website and its downloads are deleted. That's final: its id is never
used again. Two things stay: the copies that players already imported, and what this repository's history
and your issue show.

A problem with the addon itself goes to
[the addon's own page](https://github.com/Marthisdil/GW2_Chat_Messages/issues/new/choose).

## For me and my helpers

- How packs are reviewed: [REVIEWING.md](REVIEWING.md).
- **The daily run stopped?** Once a day the website is made again with new download counts. GitHub
  stops that after 60 days without activity here. To switch it on again: **Actions > Publish > Enable
  workflow**.

## Licences

- **The packs** (everything in `packs/`) are under
  [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/) (CC BY 4.0): anyone
  may use, change and pass them on, and has to name the author. The text is in [LICENSE](LICENSE).
- **Everything else** (the scripts, the website, the forms and these texts) is under the GNU Lesser
  General Public License v3 (LGPL-3.0-only). [LICENSE-CODE](LICENSE-CODE) has its text, followed by the
  GNU General Public License v3 that it builds on.

## AI Disclosure

This library was built with the help of AI. Most of the code, design notes and documentation were
written by Claude, an AI model made by Anthropic, working with me in Claude Code. I set the
direction, decide what goes in, and review every change before it's merged.

I know some players aren't comfortable with AI being used to make software, and I respect that.
If that's how you feel, no hard feelings. There are other great chat macro tools out there, and
I'd rather you use one you're happy with.

I'm just a player who enjoys Guild Wars 2. I made this to share the messages I use while I play,
and I'm sharing it in case it's useful to you too.
