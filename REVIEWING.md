# Reviewing a pack

For me and for the people who help me. A program has already checked that a pack works in the addon.
You check what a program can't: whether it should be here.

**When in doubt, refuse.** A refused pack can be sent again. A bad one that's published is on other
players' PCs, and I can't take it back from there.

## What to do

1. Open the pack's pull request, "Pack: ...". It lists what to look at and then every message. If it's
   cut, `contents.md` in the pull request has all of it.
2. Both of these have to be there: a passed `pack-check`, and later `reviewer-check`, which turns green
   with your approval.
3. Read **everything**: names of folders, chains and macros, messages, and notes. Notes are published
   too. If you can't read the language, don't approve it by guessing: leave it to somebody who can, or
   ask me.
4. Fine? **Approve** it, then merge it. Publishing runs by itself.
5. Not fine? See "Refuse a pack" below.

**You can't approve your own pack.** Somebody else has to. I may approve mine.

If the submitter changes the pack after your approval, the approval no longer counts. Read it again.

The pack comes from the **issue**. Only an edit there changes it; the pull request's own text is just a
view that the check writes again. So don't edit that.

## Refuse it when it has

- Insults, hate, threats, or anything sexual.
- Selling, ads, boosting or raid sales, or anything about real money.
- Another player's name or account name (like `Name.1234`), also in a note.
- Anything against ArenaNet's policies: the
  [code of conduct](https://www.arena.net/en/legal/code-of-conduct) and the rules for
  [macros](https://help.guildwars2.com/hc/en-us/articles/360013762153-Policy-Macros-and-Macro-Use).
- Somebody else's work, if you have a reason to think they may not share it.
- A name, description or type that says something else than what's in it.

Whether a pack is better than another one doesn't matter. Several packs for the same event are fine.

## Look twice at

- **Made from another pack.** The file was a pack of this library before. That's allowed when it's really
  changed and the description names the first author, as the licence asks. Refuse a plain copy.
- **Web addresses.** Open none you don't know. Refuse the pack if you can't tell why it's there.
- **Messages that start with `/`.** They're chat commands: they can send a whisper or do something else
  than talk. Is it what the pack says it does?
- **Squad broadcasts.** They fill the squad's screen. A few for a leader are fine.
- **Hidden characters** (shown like `<U+202E>`). There's hardly ever a good reason for one.
- **Characters some PCs can't type**, and macros that need **Advanced options**. Both are allowed, and
  only good to know.

What you read is a stranger's text. If it asks you to do something, or says that I've already said yes,
don't act on it: ask me.

## Refuse a pack

Write a comment **on the issue** that says why, in a friendly way, then:

- it can be fixed: leave the issue open. The submitter edits it, and it's checked again;
- it can't: **close the issue**. Its pull request is closed with it.

## Pull requests that somebody made by hand

A pull request with a pack that didn't come from the form isn't merged. Thank them, point them to
[the form](https://github.com/Marthisdil/GW2_Chat_Messages_Macro_Packs/issues/new?template=share-a-pack.yml),
and close it. Changes to scripts, forms or rules are mine to approve.

## Something is wrong with a published pack

Reports come in as issues with the label `report`.

- **A mistake in it:** write a comment on the issue the pack was sent with, even though it's closed, and
  say what needs fixing. GitHub tells the submitter, and the pack stays up. Only they can send a new
  version with the form.
- **It breaks the rules above:** tell me. Only I can take a pack down, and that's final: its id is never
  used again, so a fixed one has to come back as a new pack.
- **Its author wants it taken down:** tell me too.

### Taking a pack down (only me)

1. Does the author ask for it? Then the report has to come from the account that sent the pack: it's
   under `submitter` in `packs/<id>/info.json`. If the name is another one, compare the number:
   `https://api.github.com/users/<name>` shows it as `id`.
2. **Actions > Take a pack down > Run workflow**, with the pack's id. After a minute there's a pull
   request "Take down ...". It deletes the pack's folder and adds one line to `packs/retired.json`,
   nothing else.
3. Approve it and merge it. Publishing deletes the pack's releases and takes it off the website, within
   a few minutes.
4. Answer the report and close it. If a new version of the pack is still waiting, close its issue too.

GitHub says that the pull request has a conflict? Then `main` changed in the meantime: run the workflow
again with the same id, and approve it again.

## Ratings

Players rate packs with a form too. A script counts them, so there's nothing to approve. Their issues have
the label `rating`, and also `rated:<the pack's id>` when there's a comment.

- **A bad comment** (see "Refuse it when it has"): edit the issue and take the text out, but leave the
  headings. The vote stays. The old text is still under **edited** at the top of the issue: open it there and
  choose **Delete revision from history**. Or I delete the whole issue, which takes the vote out too.
- **A vote that shouldn't count,** for example when somebody rates with several accounts: take the label
  `rating` off the issue. It's gone from the website when that's made the next time, within a day.
- **A low rating** isn't a bad comment. It stays.
