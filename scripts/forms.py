# SPDX-License-Identifier: LGPL-3.0-only
"""Reads an issue made with a form.

GitHub writes a form into the issue as "### <label>", a blank line and the value. Anyone can edit that
text afterwards, so it's read strictly: what isn't the form any more is refused, never guessed.
"""
import re

from packlib import (AUTHOR_LENGTH, DESCRIPTION_LENGTH, LANGUAGES, NAME_LENGTH, TYPES, PackError,
                     clean_line, clean_tags, valid_id)

# .github/ISSUE_TEMPLATE/share-a-pack.yml has the same ids, labels, order and ticks (tests/test_forms.py).
SHARE = {
    "name": "Pack name",
    "description": "What is it for?",
    "type": "Type",
    "language": "Language",
    "tags": "Tags",
    "author": "Name to credit",
    "update_of": "New version of a pack",
    "code": "Share code",
    "file": "The pack's file",
    "translated": "Translation",
    "rules": "Before you send it",
}
TRANSLATED = ["The texts are machine-translated."]
RULES = [
    "I made this pack, or I may share it.",
    "I share it under CC BY 4.0: anyone may use, change and pass it on, and has to name me.",
    "It follows ArenaNet's policies and holds no other player's name.",
]

_EMPTY = "_No response_"  # GitHub's text for a field left empty
_LINK = re.compile(r"\[[^\n]*\]\((\S+)\)")
_MAX_LINK = 1000
_FILE = re.compile(r"https://github\.com/user-attachments/files/[0-9]{1,20}/[A-Za-z0-9._%()+-]{1,900}")
_SHARE_FORM = "Share a pack"
_USE_THE_FORM = ("This isn't the form any more. Please use the form: open a new issue with \"{}\", or put its headings "
                 "and any tick boxes back as they were.")


def parse(body: str, labels: list[str], form: str = _SHARE_FORM) -> dict[str, str]:
    """The value under each label. Every label must be there once, in this order. form: its name, for the PackError."""
    values, current = [], None
    for line in (body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        heading = line[4:].strip() if line.startswith("### ") else None
        if heading in labels:
            current = []
            values.append((heading, current))
        elif current is not None:
            current.append(line)
        elif line.strip():
            raise PackError(_USE_THE_FORM.format(form))
    if [label for label, _ in values] != list(labels):
        raise PackError(_USE_THE_FORM.format(form))
    texts = {label: "\n".join(lines).strip() for label, lines in values}
    return {label: "" if text == _EMPTY else text for label, text in texts.items()}


def share_fields(body: str) -> dict:
    """What the submitter filled in, cleaned. file_url is safe to download, the file itself isn't.

    Either code or file_url is "", never both. The code is as it was pasted: share_code.decode reads it.
    """
    values = parse(body, list(SHARE.values()))
    form = {field: values[label] for field, label in SHARE.items()}
    translated = _ticks(form["translated"], TRANSLATED)
    if not all(_ticks(form["rules"], RULES)):
        raise PackError(f"Please tick every box under \"{SHARE['rules']}\". A pack can't be published without them.")
    code, file = _code(form["code"]), form["file"]
    if code and file:
        raise PackError("Please use the share code or the file, not both.")
    if not code and not file:
        raise PackError("The pack is missing: paste its share code, or drag the .json file into the form.")
    return {
        "name": clean_line(form["name"], "pack's name", *NAME_LENGTH),
        "description": clean_line(form["description"], "description", *DESCRIPTION_LENGTH),
        "type": _choice(form["type"], TYPES, SHARE["type"]),
        "language": _choice(form["language"], LANGUAGES, SHARE["language"]),
        "tags": clean_tags(form["tags"]),
        "author": clean_line(form["author"], "name to credit", *AUTHOR_LENGTH),
        "machine_translated": translated[0],
        "update_of": _update_of(form["update_of"]),
        "code": code,
        "file_url": _file_url(file) if file else "",
    }


def _ticks(text: str, labels: list[str]) -> list[bool]:
    ticks = []
    for line in filter(None, map(str.strip, text.split("\n"))):
        found = re.fullmatch(r"- \[([ xX])\] (.*)", line)
        if not found or len(ticks) == len(labels) or found[2] != labels[len(ticks)]:
            raise PackError(_USE_THE_FORM.format(_SHARE_FORM))
        ticks.append(found[1] != " ")
    if len(ticks) != len(labels):
        raise PackError(_USE_THE_FORM.format(_SHARE_FORM))
    return ticks


def _choice(text: str, choices: dict[str, str], label: str) -> str:
    for key, shown in choices.items():
        if text == shown:
            return key
    raise PackError(f"\"{label}\" must be one of the form's choices.")


def _update_of(text: str) -> str:
    pack_id = text.lower()
    if pack_id and not valid_id(pack_id):
        raise PackError(f"\"{SHARE['update_of']}\" must be the pack's id, like end-of-dragons. The website shows it "
                        "with the pack. Leave it empty for a new pack.")
    return pack_id


def _code(text: str) -> str:
    """The code without the fence GitHub puts around it, because the form shows it as a code block."""
    lines = text.split("\n")
    if len(lines) > 1 and lines[0] in ("```text", "```") and lines[-1] == "```":
        text = "\n".join(lines[1:-1]).strip()
    return "" if text == _EMPTY else text


def _file_url(text: str) -> str:
    if text.count("://") > 1 or "\n" in text:
        raise PackError("Please attach one file only. A pack is one export.")
    link = _LINK.fullmatch(text) if len(text) <= _MAX_LINK else None  # a long text is slow to search
    url = link[1] if link else text
    if not _FILE.fullmatch(url):
        raise PackError("The file must be uploaded to the issue itself: drag the .json file into the form. A link to "
                        "another place isn't read.")
    return url
