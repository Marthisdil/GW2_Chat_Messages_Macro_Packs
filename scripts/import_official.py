# SPDX-License-Identifier: LGPL-3.0-only
"""Takes over my own packs, the ones that come from the addon's repository.

    py scripts/import_official.py <folder> --exe <PackCheck.exe>

The folder has them as <language>/<pack>.json for English and <language>/<pack>_<language>.json for the
others. A new pack gets version 1, a changed one the next version, and one that's the same isn't touched.
Nothing is written if anything is wrong. Exit code: 0 = done, 1 = something is wrong (printed).
"""
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from check_packs import ROOT, check_packs, for_log, load_pin, read_info, run_check
from contents import contents_md
from packlib import OWNER_ID, PackError, check_info, clean_tags, dump, marked, sections

LANGUAGES = ("en", "de", "fr", "es")  # PackCheck knows our packs in these

# Each pack's description and tags, the same in every language. The website finds maps and the pack's own
# names without tags. The tags are the English names, for those who search a translated pack with them.
ABOUT = {
    "core-tyria": (
        "Callouts for the big group events on the core maps, from Queensdale to the temples of Orr. The world bosses "
        "have a pack of their own.",
        "core, group events, orr, temples, temple of balthazar, temple of grenth, temple of melandru, gates of arah, "
        "citadel of flame, battle of fort salma, skrittsburgh center, ogre wars, fort cadence, the kodan claw"),
    "end-of-dragons": (
        "Callouts for the metas of Cantha, up to the Battle for the Jade Sea with Soo-Won.",
        "eod, cantha, soo-won, the battle for the jade sea, aetherblade assault, kaineng blackout, gang war, "
        "aspenwood, the jade crisis, club canach"),
    "heart-of-thorns": (
        "Callouts for the metas of the Maguuma Jungle: the night bosses, Tarir, the Chak Gerent and Dragon's Stand.",
        "hot, maguuma, night bosses, tarir, octovine, chak gerent, mouth of mordremoth"),
    "icebrood-saga": (
        "Callouts for the metas and big events of Grothmar Valley, Bjora Marches and Drizzlewood Coast.",
        "ibs, drakkar, claw of jormag, battle cry, storms of winter, champion of the ice dragon, "
        "a concert for the ages, haunting of doomlore shrine, ooze pit trials, effigy"),
    "janthir-wilds": (
        "Callouts for the metas and big events of Janthir, up to A Titanic Voyage in Bava Nisos.",
        "jw, janthir, a titanic voyage, of mists and monsters, sleuth brawlfields, valley of agony, wraith's pass, "
        "blood phenom's corridor, titan"),
    "living-world-season-2": (
        "Callouts for Dry Top and the Silverwastes: the crash site, the sandstorm, the breach and the Vinewrath.",
        "lws2, ls2, sandstorm, crash site, breach, vinewrath"),
    "living-world-season-3": (
        "Callouts for the bigger events of Living World Season 3, from Bloodstone Fen to Draconis Mons.",
        "lws3, ls3, bloodstone maw, fragmented wastes, spirits of the canyons, beacons of koda, white mantle control, "
        "shrine power grid, cull the destroyers"),
    "living-world-season-4": (
        "Callouts for the metas and big events of Living World Season 4, from Palawadan to Dragonfall.",
        "lws4, ls4, palawadan, sunspear uprising, gathering storms, the specimen chamber, scarab plague, "
        "death-branded shatterer, hunt the hunter, thunderhead keep, the oil floes, kralkatorrik"),
    "path-of-fire": (
        "Callouts for the metas and big events of the Crystal Desert, from Casino Blitz to Serpents' Ire.",
        "pof, elona, casino blitz, buried treasure, path to ascension, augury rock, doppelganger, maws of torment, "
        "junundu rising, forged with fire, serpents' ire"),
    "secrets-of-the-obscure": (
        "Callouts for the metas of Skywatch Archipelago, Amnytas and Inner Nayos.",
        "soto, wizard's tower, the defense of amnytas, the road to heitor, the fangs that gnash, "
        "into the spider's lair, rifts, kryptis"),
    "visions-of-eternity": (
        "Callouts for the metas of Castora, from Hammerhart Rumble to Depths of Cruelty.",
        "voe, castora, hammerhart rumble, secrets of the weald, shackles of the ancients, depths of cruelty, "
        "the all seer, kuda"),
    "world-bosses": (
        "Callouts for the core world bosses, from the Shadow Behemoth to Tequatl, Triple Trouble and the Karka Queen.",
        "world boss, shadow behemoth, fire elemental, great jungle wurm, svanir shaman chief, modniir ulgoth, "
        "taidha covington, the shatterer, megadestroyer, golem mark ii, claw of jormag, triple trouble, tequatl, "
        "karka queen"),
}


def import_packs(command: list[str], source: Path, packs: Path, max_format: int, now: datetime) -> list[str]:
    """What it changed in packs/, one line for each pack. command starts PackCheck."""
    found = _found(source)
    if not found:
        raise PackError("There are no packs in this folder. It should have en, de, fr and es in it.")
    retired = json.loads((packs / "retired.json").read_bytes())
    date = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    # All are made before the first is written, so that a problem leaves everything as it was.
    made = [_made(command, *one, packs, retired, max_format, date) for one in found]
    changed = []
    for info, data, what in made:
        if what:
            folder = packs / info["id"]
            folder.mkdir(exist_ok=True)
            # In this order the next run sees that one which stopped here isn't finished: pack.json still differs.
            (folder / "contents.md").write_bytes(contents_md(info, json.loads(data)).encode())
            (folder / "info.json").write_bytes(dump(info))
            (folder / "pack.json").write_bytes(data)
            changed.append(f"{info['id']}: {what}")
    return changed


def _found(source: Path) -> list[tuple[Path, str, str]]:
    """Every file with its pack and language."""
    found = []
    for folder in sorted(path for path in source.iterdir() if path.is_dir()):
        language = folder.name
        if language not in LANGUAGES:
            raise PackError(f"The folder {language} is no language that our packs come in.")
        end = "" if language == "en" else f"_{language}"
        for file in sorted(folder.glob("*.json")):
            if not file.stem.endswith(end):
                raise PackError(f"{language}/{file.name}: its name should end in {end}.json")
            pack = file.stem.removesuffix(end)
            if pack not in ABOUT:
                raise PackError(f"{pack}: it has no description yet. Add it to ABOUT in scripts/import_official.py.")
            found.append((file, pack, language))
    return found


def _made(command: list[str], file: Path, pack: str, language: str, packs: Path, retired: dict, max_format: int,
          date: str) -> tuple[dict, bytes, str]:
    """info.json, pack.json, and what's new about them ("" if nothing is)."""
    pack_id = pack if language == "en" else f"{pack}-{language}"
    if pack_id in retired:
        raise PackError(f"{pack_id}: it was taken down, and its id is never used again.")
    sent = file.read_bytes()
    top = [node for children in sections(json.loads(sent)).values() for node in children]
    if len(top) != 1 or top[0]["type"] != "folder":
        raise PackError(f"{pack_id}: it should be one folder with everything in it.")
    name = top[0]["name"]
    result, data = run_check(command, sent, name, max_format)
    if data is None:
        raise PackError(f"{pack_id}: " + " ".join(result["errors"]))
    description, tags = ABOUT[pack]
    info = {"id": pack_id, "name": name, "description": description, "type": "metas", "language": language,
            "tags": clean_tags(tags), "author": "Chat Messages", "submitter": {"id": OWNER_ID, "name": "Marthisdil"},
            "version": 1, "added": date, "updated": date, "official": True, "machine_translated": language != "en"}
    what = "version 1"
    if (packs / pack_id / "pack.json").exists():  # it's written last, so without it the pack is still new
        old = read_info(packs / pack_id)
        if not old["official"]:
            raise PackError(f"{pack_id}: a player's pack has this id.")
        info.update({key: old[key] for key in ("version", "added", "updated")})
        if (packs / pack_id / "pack.json").read_bytes() != marked(data, info):  # with the old version in its mark
            info.update(version=old["version"] + 1, updated=date)
            what = f"version {info['version']}"
        else:
            what = "" if info == old else "its description or tags"
    check_info(info)
    return info, marked(data, info), what


def _command(exe: str) -> list[str]:  # replaced in the tests
    return [exe]


def main(arguments: list[str]) -> int:
    match arguments:
        case [folder, "--exe", exe]:
            command, packs, max_format = _command(exe), ROOT / "packs", load_pin()["max_format"]
            try:
                changed = import_packs(command, Path(folder), packs, max_format, datetime.now(UTC))
            except PackError as error:
                print(for_log(str(error)))
                return 1
            for one in changed:
                print(one)
            problems = check_packs(command, packs, max_format)  # with the rules for official packs
            for problem in problems:
                print(for_log(problem))
            print(f"{len(changed)} changed, {len(problems)} problems")
            return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
