# SPDX-License-Identifier: LGPL-3.0-only
"""What a reviewer reads: contents.md, the points to look at, and Markdown that's safe to post.

A pack's texts are a stranger's. They get into Markdown only through md_code and md_block, where
GitHub neither links, formats nor notifies anyone. The points hold the texts as they are: whoever
shows one puts it through md_code.
"""
import json
import re
import unicodedata
from collections import Counter

from packlib import LANGUAGES, TYPES, is_hidden, sections

# No pattern repeats something that repeats, and every repeat has a limit, so no text is slow to search.
_WEB = re.compile(
    r"://|\bwww\.|[\w-]\.[a-z]{2,24}/\w|"
    r"[\w-]\.(?:com|net|org|info|biz|gg|io|co|me|tv|ly|eu|de|fr|es|uk|ru|cn|xyz|app|dev|shop|store|"
    r"site|online|link|live|club|top|pro|vip|"
    r"pl|it|nl|ca|us|ch|se|jp|kr|br|cc|ws)(?![a-z0-9-])", re.IGNORECASE)
_ACCOUNT_NAME = re.compile(r"[^\W\d_]\w{0,27}\.[0-9]{4}(?![0-9])")  # Name.1234
_SECTION_TITLES = {"library": "Library", "chains": "Chains", "scheduled": "Scheduled"}
MAX_POINTS = 100  # of each kind, so that many of one can't bury another
_KIND_TITLES = {
    "origin": "Made from another pack",
    "web": "Web addresses", "account": "Words like an account name (Name.1234)", "command": "Chat commands",
    "broadcast": "Squad broadcasts", "hidden": "Hidden characters", "note": "Notes (they're published)",
    "characters": "Characters some PCs can't type", "advanced": "Needs Advanced options",
    "recipient": "Whispers without a name", "more": "Not listed"}


# --- Markdown ----------------------------------------------------------------------------------

def _shown(text: str, keep: str = "") -> str:
    """Text with its hidden characters written out: <U+202E>."""
    return "".join(f"<U+{ord(c):04X}>" if is_hidden(c) and c not in keep else c for c in text)


def _fence(text: str, least: int) -> str:
    return "`" * max(least, 1 + max((len(run) for run in re.findall("`+", text)), default=0))


def md_code(text: str) -> str:
    """Inline code on one line."""
    text = _shown(" ".join(text.split()))
    if not text:
        return "` `"
    fence = _fence(text, 1)
    space = " " if text[0] == "`" or text[-1] == "`" else ""
    return f"{fence}{space}{text}{space}{fence}"


def md_block(text: str) -> str:
    """A code block; only line breaks keep their meaning."""
    fence = _fence(text, 3)
    return f"{fence}\n{_shown(text, keep=chr(10))}\n{fence}"


def md_list(items: list[str], room: int) -> str:
    """A list of Markdown lines, at most room characters long: "...and 5 more." ends one that's cut."""
    lines, left = [], room - 30
    for item in items:
        left -= len(item) + 3
        if left < 0:
            lines.append(f"- ...and {len(items) - len(lines)} more.")
            break
        lines.append(f"- {item}")
    return "\n".join(lines)


def cut_md(text: str, room: int, more: str) -> str:
    """A text made of md_block's blocks, at most room characters long. more ends one that's cut."""
    if len(text) <= room:
        return text
    lines, fence, left = [], "", room - len(more) - 100  # for the line breaks and a fence
    for line in text.split("\n"):
        left -= len(line) + 1
        if left < 0:
            break
        lines.append(line)
        if re.fullmatch("`{3,}", line) and fence in ("", line):
            fence = "" if fence else line
    return "\n".join(lines + [fence] * bool(fence) + ["", more])


# --- Points ------------------------------------------------------------------------------------

def points(pack: dict, checked: list[dict]) -> list[dict]:
    """What a reviewer should look at: PackCheck's points, then these, in the pack's order."""
    found, count = list(checked), Counter()

    def add(kind, where, text):
        count[kind] += 1
        if count[kind] <= MAX_POINTS:
            found.append({"kind": kind, "where": where, "text": text})

    def search(where, text, keep=""):
        plain = unicodedata.normalize("NFKC", text)  # full-width letters as ordinary ones
        if _WEB.search(plain):
            add("web", where, text)
        if _ACCOUNT_NAME.search(plain):
            add("account", where, text)
        if any(is_hidden(c) and c not in keep for c in text):
            add("hidden", where, text)

    for path, node in _with_paths(pack):
        search(path, node["name"])
        for note in filter(None, (node.get("note"), node.get("chain_note"))):
            add("note", f"{path}, note", note)
            search(f"{path}, note", note, keep="\n")
        for number, line in enumerate(node["lines"] if node["type"] == "macro" else (), 1):
            where, message = f"{path}, line {number}", line["message"]
            search(where, message)
            if line.get("whisper_to"):
                search(where, line["whisper_to"])
            if message.lstrip().startswith("/"):
                add("command", where, message)
            if line.get("squad_broadcast"):
                add("broadcast", where, message)
    return found + [{"kind": kind, "where": "The whole pack", "text": f"...and {number - MAX_POINTS} more."}
                    for kind, number in count.items() if number > MAX_POINTS]


def points_md(found: list[dict], room: int) -> str:
    """The points by kind, at most room characters long. Every kind is named, whatever else is cut."""
    kinds = {}
    for point in found:
        kinds.setdefault(point["kind"], []).append(point)
    parts = []
    for kind, some in kinds.items():
        title = f"**{_KIND_TITLES.get(kind) or md_code(kind)}**"
        lines = [_point_md(point["where"], point["text"]) for point in some]
        parts.append(f"{title}\n\n{md_list(lines, room // len(kinds) - len(title) - 4)}")
    return "\n\n".join(parts)


def _point_md(where: str, text: str) -> str:
    """At most 2,800 characters, though a hidden one takes up to 9. The place is the less important part."""
    return ": ".join(md_code(part) for part in (_short(_shown(where), 150), _short(text, 250)) if part)


def _short(text: str, length: int) -> str:
    return text if len(text) <= length else text[:length] + "..."


def _with_paths(pack: dict):
    def walk(children, above):
        for node in children:
            path = above + node["name"]
            yield path, node
            if node["type"] != "macro":
                yield from walk(node["children"], path + " > ")
    for children in sections(pack).values():
        yield from walk(children, "")


# --- contents.md -------------------------------------------------------------------------------

def contents_md(info: dict, pack: dict) -> str:
    """Every text of the pack, to read without the addon. The same pack always gives the same text."""
    parts = [f"# {md_code(info['name'])}", md_code(info["description"]),
             f"By {md_code(info['author'])}. {TYPES[info['type']]}, {LANGUAGES[info['language']]}. "
             f"Version {info['version']}."]
    for section, children in sections(pack).items():
        lines = []
        for node in children:
            _describe(node, "", lines)
        parts += [f"## {_SECTION_TITLES[section]}", md_block("\n".join(lines))]
    return "\n\n".join(parts) + "\n"


def _describe(node: dict, indent: str, lines: list[str]) -> None:
    lines.append(f"{indent}{node['type'].capitalize()}: {_shown(node['name'])}{_settings(node)}")
    indent += "  "
    for note in filter(None, (node.get("note"), node.get("chain_note"))):
        lines += [f"{indent}Note: {_shown(one)}" for one in note.split("\n")]
    if node["type"] != "macro":
        for child in node["children"]:
            _describe(child, indent, lines)
        return
    if "schedule" in node:
        lines.append(f"{indent}Schedule: {_shown(json.dumps(node['schedule'], ensure_ascii=False))}")
    lines += [f"{indent}[{_channel(line)}] {_shown(line['message'])}" for line in node["lines"]]


def _settings(node: dict) -> str:
    settings = []
    if node.get("map_ids"):
        settings.append("maps: " + ", ".join(map(str, node["map_ids"])))
    if node.get("game_modes"):
        settings.append("game modes: " + ", ".join(node["game_modes"]))
    if node.get("cooldown_sec"):
        settings.append(f"cooldown: {node['cooldown_sec']} s")
    if node.get("random_line") is True:
        settings.append("one line at random")
    return f" ({'; '.join(settings)})" if settings else ""


def _channel(line: dict) -> str:
    if line.get("squad_broadcast"):
        return "Squad broadcast"
    name = _shown(line["channel"]).capitalize()
    return f"{name} to {_shown(line['whisper_to'])}" if line.get("whisper_to") else name
