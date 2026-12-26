# The mark in a published pack

**Why:** the addon's Get packs window will update packs. To do that it has to know which pack of the
library a file is, and which version, also when a player downloaded it from the website. The addon's
design has this mark ("Macro pack library", decision 10), but it isn't built.

**Goal:** every file the library publishes says which pack it is, from before the first player's pack on.

**Not goals:** a second identifier beside the id; proof that a file is real (the list's SHA-256 is for
that); any change to the addon or to PackCheck.

**It has failed if:** a submitter can choose what the mark says; a marked file gives a warning in the
released addon; the published file isn't the approved one on `main`.

## Approaches

- **A. The scripts here add it (chosen by the owner, 2026-12-25).** PackCheck cleans the file as before,
  then one shared function adds the mark. No addon change and no new pin, so it can go out now. Every
  script that makes or compares a `pack.json` has to use that function.
- **B. PackCheck adds it** (what the addon's design says). One program writes the whole file. But it needs
  a pin that isn't a release's, or waits for the next one, and packs published until then have no mark.
- **C. Only the release's file gets it.** Then that file isn't the one on `main` any more, and comparing
  the two is what finds a swapped file.

**Now, not with the window:** only the submitter updates a pack, so a player's pack published without
the mark would need them to send it again.

## The mark

At the top level of `packs/<id>/pack.json`, always these four, always the same as in `info.json`:

```json
"pack": { "author": "Chat Messages", "id": "end-of-dragons", "name": "End of Dragons", "version": 2 }
```

Not on the folders: today's addon would show them as **NEWER VERSION**. At the top level it ignores the
field. The file is written the way `packlib.dump` writes JSON.

Tried on 2026-12-25 with the real PackCheck and all 48 packs: with the mark in the file there's no
error or warning, and what comes out is the file without the mark, byte for byte.

## What changes

1. **`scripts/packlib.py`:** a function that takes PackCheck's file and `info`, and gives the marked file.
   The only place that knows what the mark looks like. A file that's over 1 MB with its mark is refused.
2. **`scripts/submission.py`:** `apply` marks the pack when its id and version are settled. The first job
   can't know them. A submitter with a file that's too big gets the usual answer.
3. **Another pack's mark in a sent file**, at its top level or on a top folder (where the addon will keep
   it): PackCheck takes it out. For each other pack than the one being updated, at most 10, the reviewer
   gets a point: "The file came from the pack `<id>`". Only a valid id is shown; anything else is ignored.
   It refuses nothing: the reviewer decides.
4. **`scripts/check_packs.py`, `publish.py`:** a `pack.json` is right when it's PackCheck's file with the
   mark from its `info.json`. So a missing or wrong mark is refused in CI and again before publishing.
5. **`scripts/import_official.py`:** compares and writes marked files.
   - A pack without a mark counts as changed, and gets the next version.
   - When only the version in the mark would differ, nothing changed: it compares with the old version's
     mark, or every import would raise every version.
6. **Our 48 packs become version 2**, in the same pull request, because the new check refuses them
   without a mark. The source is their present files, put into the folders the import wants, so that only
   the mark changes and no text is made again.
7. **`tests/samples/packs`** get marks. **`CLAUDE.md`** gets a rule: the mark comes only from that
   function, never from a submitter.

The website and `packs.json` don't change. Size and SHA-256 are made from the marked file by themselves.

## Tests

Each is written before its code: the mark's exact bytes; the size limit; a new pack, and a new version
with the next number in its mark; a false mark in a submission is replaced; the reviewer's point (another
pack, the same pack, a broken mark); a missing, wrong or old mark is refused by the check and by
publishing; an import that's run twice changes nothing the second time. Then the real PackCheck on all
packs, here and in CI.

## Putting it out

The owner merges the pull request, and publishing makes 48 releases (version 2). Version 1 stays up.
A submission whose pull request is open at that moment has no mark: editing its issue makes it again.
There was none on 2026-12-25.

## For the addon, not built here

To go into its design, in a session there:

- The mark is written by the scripts here, not by `tools/pack_check/`, and it's out before the window.
- **Folders without a mark** (imported before the window was out): the window offers to connect them
  (owner, 2026-12-25). When a folder has a library pack's name and most of its macros, the window asks
  once whether it's that pack. Yes marks the folder. Its version isn't known, so every macro that differs
  starts unticked.
- My calls, to be settled there: "most" is at least half of the pack's macros by name; the answer No is
  remembered; it asks in the window only, never at start.
