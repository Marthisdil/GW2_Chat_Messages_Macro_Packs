# A pack stays listed until its new version is published

**Why:** the website left out every pack whose version on `main` had no release. So when publishing failed,
or refused a new version, the pack disappeared, although its earlier version was still published. After a
merge with many packs the website could be nearly empty.

**Goal:** only taking a pack down, or a release that isn't what was approved, takes it off the website.

**It has failed if:** the website lists something that wasn't approved or isn't what its release holds, or
a pack that was taken down stays.

## Approaches

- **A. Don't deploy when `verify` or `release` failed.** One line. But one stuck pack then stops the whole
  website: new packs, download counts and take-downs. And a refused version doesn't fail the run, so its
  pack would still disappear.
- **B. Keep what the website lists now (chosen by the owner, 2026-12-25).** Only that pack stays behind.
- **C. Find the earlier version in the releases and check its approval again.** It doesn't need the present
  website, but an old approval may not count any more (a helper left), and good packs would disappear.

## The rule

When the version on `main` has no release, the pack keeps its present entry and file, if:

1. it's still on `main` and not in `packs/retired.json`;
2. the website lists it now: only `main` can deploy that, so it was checked before;
3. the release of that version still holds exactly the listed file (SHA-256 and size).

Name, description and the rest stay those of the earlier version. If its release holds another file, the
pack is left out and the run fails. If the website doesn't answer, or its file isn't the listed one, the
run fails and the present website stays. A version that has a release but fails the checks is left out, as
before.

**Known limit:** when a new version is there to repair a bad one and publishing fails, the bad one stays
listed until a later run works. Taking the pack down still removes it.
