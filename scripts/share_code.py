# SPDX-License-Identifier: LGPL-3.0-only
"""Reads a share code, as the addon's "Copy share code" makes it: CHATMSG1: and the export in base64.

The number is the encoding's version. A code is read strictly, never guessed: one that was cut off or changed is
refused. The addon's own reader is src/ShareCode.cpp in its repository.
"""
import base64
import re

from packlib import PackError

MAX_CODE = 65_536  # characters, as many as GitHub takes for an issue; what's in it is always under packlib.MAX_FILE

_START = re.compile(r"CHATMSG([1-9][0-9]*):")
_VERSION = "1"


def decode(text: str) -> bytes:
    """The export in a share code: the same bytes as a file of it, and as untrusted. A PackError is for the submitter."""
    code = re.sub(r"[ \t\r\n]+", "", text)  # an app may break the line; any other character doesn't belong there
    start = _START.match(code)
    if not start:
        raise PackError("This isn't a share code: it has to start with CHATMSG1:. Copy it again in the game.")
    if start[1] != _VERSION:
        raise PackError("This share code was made by a newer version of the addon than the library knows. Attach the "
                        "file instead.")
    if len(code) > MAX_CODE:
        raise PackError("The share code is too long: at most 65,536 characters. Attach the file instead.")
    packed = code[start.end():]
    try:
        data = base64.b64decode(packed, validate=True)
    except ValueError:
        data = b""
    if not data or base64.b64encode(data).decode() != packed:  # validate lets some changed codes through
        raise PackError("The share code is damaged: a part is missing or changed. Copy it again in the game and paste "
                        "all of it.")
    return data
