# SPDX-License-Identifier: LGPL-3.0-only
"""What a pack is: its id, its info.json, and what the list says about its contents.

Everything here may come from a stranger. A PackError is a text the submitter can read, and it
never repeats what they wrote, so it's safe to show anywhere.
"""
import json
import re
import unicodedata
from datetime import datetime

TYPES = {"metas": "Metas and world bosses", "raids": "Raids and strikes", "fractals": "Fractals",
         "dungeons": "Dungeons", "wvw": "WvW", "pvp": "PvP", "squad": "Squad leading", "guild": "Guild",
         "roleplay": "Roleplay", "fun": "Fun and greetings", "other": "Other"}
LANGUAGES = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "zh": "Chinese",
             "other": "Other"}
OWNER_ID = 98221  # the GitHub account Marthisdil

ID_LENGTH = (3, 60)
NAME_LENGTH = (3, 60)
DESCRIPTION_LENGTH = (1, 300)
AUTHOR_LENGTH = (1, 60)
MAX_TAGS = 15
MAX_TAG_LENGTH = 30
MAX_LEVELS = 6  # folders and chains above a macro, as in the addon
MAX_FILE = 1024 * 1024  # bytes of a pack.json, and of a file that's sent

SECTIONS = {"library": "root", "chains": "chains", "scheduled": "scheduled"}  # name: the export's field
GAME_MODES = ("pve", "wvw", "pvp")

_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_LIKE_A_VERSION = re.compile(r"-v[0-9]+\Z")  # a release is called <id>-v<version>
_WINDOWS = re.compile(r"con|prn|aux|nul|(com|lpt)[1-9]")  # no folder can have such a name
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_ACCOUNT = re.compile(r"[A-Za-z0-9_-]{1,39}")
_HIDDEN = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
# Blank all the same, though Unicode calls them letters, marks or symbols. Not U+FE0F: emoji use it.
_BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\uffa0\U000e0000-\U000e0fff]")


class PackError(Exception):
    """What's wrong, in words for the submitter."""


# --- Texts -------------------------------------------------------------------------------------

def is_hidden(char: str) -> bool:
    """Control, direction-changing, invisible and private characters, and Unicode's line breaks."""
    return unicodedata.category(char) in _HIDDEN or _BLANK.match(char) is not None


def clean_line(text: str, what: str, low: int, high: int) -> str:
    """One line with its white space joined, between low and high characters long."""
    line = " ".join(text.split())
    for char in line:
        if is_hidden(char):
            raise PackError(f"The {what} holds a hidden character (U+{ord(char):04X}). Type it again "
                            "instead of pasting it.")
    if len(line) < low:
        raise PackError(f"The {what} is missing." if not line else
                        f"The {what} is too short: at least {low} characters.")
    if len(line) > high:
        raise PackError(f"The {what} is too long: {len(line)} characters, at most {high}.")
    return line


def clean_tags(text: str) -> list[str]:
    """The tags between the commas, in lower case, each once."""
    tags = list(dict.fromkeys(clean_line(part, "tag", 1, MAX_TAG_LENGTH)
                              for part in text.lower().split(",") if part.strip()))
    if len(tags) > MAX_TAGS:
        raise PackError(f"Too many tags: {len(tags)}, at most {MAX_TAGS}.")
    return tags


# --- Ids ---------------------------------------------------------------------------------------

def _needs_suffix(text: str) -> bool:
    return bool(_LIKE_A_VERSION.search(text) or _WINDOWS.fullmatch(text))


def valid_id(text: str) -> bool:
    return (isinstance(text, str) and ID_LENGTH[0] <= len(text) <= ID_LENGTH[1]
            and _ID.fullmatch(text) is not None and not _needs_suffix(text))


def make_id(name: str, taken: set[str], issue: int) -> str:
    """A free id made from the pack's name, or from the issue when the name has no a-z or 0-9."""
    plain = unicodedata.normalize("NFKD", name).casefold()
    plain = "".join(c for c in plain if not unicodedata.combining(c) and c not in "'’`")
    base = _cut(re.sub(r"[^a-z0-9]+", "-", plain).strip("-"), ID_LENGTH[1])
    if len(base) < ID_LENGTH[0]:
        base = f"pack-{issue}"
    if _needs_suffix(base):
        base = _cut(base, ID_LENGTH[1] - len("-pack")) + "-pack"
    made, number = base, 1
    while made in taken:
        number += 1
        made = _cut(base, ID_LENGTH[1] - len(f"-{number}")) + f"-{number}"
    return made


def _cut(text: str, length: int) -> str:
    return text[:length].rstrip("-")


# --- info.json ---------------------------------------------------------------------------------

def _is_int(value) -> bool:
    return type(value) is int  # True is an int for isinstance


def _is_clean(value, low: int, high: int) -> bool:
    return isinstance(value, str) and clean_line(value, "text", low, high) == value


def _is_tags(value) -> bool:
    return (isinstance(value, list) and all(isinstance(tag, str) for tag in value)
            and clean_tags(",".join(value)) == value)


def _is_submitter(value) -> bool:
    return (isinstance(value, dict) and set(value) == {"id", "name"} and _is_int(value["id"])
            and value["id"] > 0 and isinstance(value["name"], str)
            and _ACCOUNT.fullmatch(value["name"]) is not None)


def _is_date(value) -> bool:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


_FIELDS = {
    "id": valid_id,
    "name": lambda value: _is_clean(value, *NAME_LENGTH),
    "description": lambda value: _is_clean(value, *DESCRIPTION_LENGTH),
    "type": lambda value: isinstance(value, str) and value in TYPES,
    "language": lambda value: isinstance(value, str) and value in LANGUAGES,
    "tags": _is_tags,
    "author": lambda value: _is_clean(value, *AUTHOR_LENGTH),
    "submitter": _is_submitter,
    "version": lambda value: _is_int(value) and value >= 1,
    "added": _is_date,
    "updated": _is_date,
    "official": lambda value: isinstance(value, bool),
    "machine_translated": lambda value: isinstance(value, bool),
}


def check_info(info: dict) -> None:
    """Raises PackError unless info is exactly what info.json holds."""
    if not isinstance(info, dict) or set(info) != set(_FIELDS):
        raise PackError("info.json doesn't have exactly the fields it should.")
    for field, good in _FIELDS.items():
        try:
            fine = good(info[field])
        except PackError:
            fine = False
        if not fine:
            raise PackError(f"info.json: \"{field}\" isn't right.")


# --- pack.json ---------------------------------------------------------------------------------

def sections(pack: dict) -> dict[str, list]:
    """The pack's sections that hold something, checked: {"library": [...], "chains": [...], ...}.

    Raises PackError when it isn't an export the addon could have written, so whoever walks the
    result needs no checks of their own.
    """
    if not isinstance(pack, dict) or not _is_int(pack.get("format")) or pack["format"] < 1 \
            or pack.get("kind") != "export":
        raise PackError("The file isn't a Chat Messages export.")
    found = {}
    for section, field in SECTIONS.items():
        if field in pack or section == "library":
            holder = pack.get(field)
            children = _children(holder)
            for node in children:
                _check_node(node, section, 1)
            if children:
                found[section] = children
    return found


def _require(good: bool) -> None:
    if not good:
        raise PackError("The file isn't a Chat Messages export, or it's damaged.")


def _children(holder) -> list:
    _require(isinstance(holder, dict) and isinstance(holder.get("children"), list))
    return holder["children"]


def _check_node(node, section: str, level: int, in_chain: bool = False) -> None:
    _require(isinstance(node, dict) and isinstance(node.get("name"), str) and node["name"] != "")
    kind = node.get("type")
    allowed = ("macro",) if in_chain else ("folder", "chain") if section == "chains" else ("folder", "macro")
    _require(isinstance(kind, str) and kind in allowed)
    maps, modes = node.get("map_ids", []), node.get("game_modes", [])
    _require(isinstance(maps, list) and all(_is_int(map_id) for map_id in maps))
    _require(isinstance(modes, list) and all(isinstance(m, str) and m in GAME_MODES for m in modes))
    _require(isinstance(node.get("schedule", {}), dict))
    for note in ("note", "chain_note"):
        _require(isinstance(node.get(note, ""), str))
    if kind == "macro":
        _require(isinstance(node.get("lines"), list) and _is_int(node.get("cooldown_sec", 0)))
        for line in node["lines"]:
            _require(isinstance(line, dict) and isinstance(line.get("channel"), str)
                     and isinstance(line.get("message"), str) and isinstance(line.get("whisper_to", ""), str)
                     and isinstance(line.get("squad_broadcast", False), bool))
        return
    if level > MAX_LEVELS:
        raise PackError(f"Folders are nested too deep: at most {MAX_LEVELS} levels, chains included.")
    for child in _children(node):
        _check_node(child, section, level + 1, kind == "chain")


def nodes(pack: dict):
    """Every folder, chain and macro of the pack, in its order."""
    waiting = [node for children in reversed(sections(pack).values()) for node in reversed(children)]
    while waiting:
        node = waiting.pop()
        yield node
        if node["type"] != "macro":
            waiting.extend(reversed(node["children"]))


def name_tree(pack: dict) -> dict:
    """The names for the list: a macro is its name, a folder ["f", name, [...]], a chain ["c", ...]."""
    def names(children):
        return [node["name"] if node["type"] == "macro" else
                [node["type"][0], node["name"], names(node["children"])] for node in children]
    return {section: names(children) for section, children in sections(pack).items()}


def facts(pack: dict) -> dict:
    """What the list says about a pack besides info.json and the names."""
    every = list(nodes(pack))
    count = {kind: sum(node["type"] == kind for node in every) for kind in ("folder", "chain", "macro")}
    return {
        "folders": count["folder"], "chains": count["chain"], "macros": count["macro"],
        "map_ids": sorted({map_id for node in every for map_id in node.get("map_ids", [])}),
        "game_modes": sorted({mode for node in every for mode in node.get("game_modes", [])}),
        "needs_advanced": any(node.get("cooldown_sec", 0) > 0 for node in every),
        "export_format": pack["format"],
    }


# --- Files -------------------------------------------------------------------------------------

def dump(value) -> bytes:
    """JSON as this repository keeps it: the same value always gives the same bytes."""
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n").encode()


def marked(data: bytes, info: dict) -> bytes:
    """PackCheck's file with the mark that says which pack it is, for the addon's updates.

    The only place that makes a mark. One that was in the file never survives.
    """
    made = dump({**json.loads(data), "pack": {field: info[field] for field in ("id", "version", "name", "author")}})
    if len(made) > MAX_FILE:
        raise PackError("With the pack's id and version added, the file is over 1 MB. Make the pack a little smaller.")
    return made
