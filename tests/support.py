# SPDX-License-Identifier: LGPL-3.0-only
"""What the tests share: the path to scripts/, and small packs to test with."""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "tests" / "samples"
sys.path.insert(0, str(ROOT / "scripts"))


def macro(name, *lines, **fields):
    return {"type": "macro", "name": name, "lines": list(lines), **fields}


def folder(name, *children, **fields):
    return {"type": "folder", "name": name, "children": list(children), **fields}


def chain(name, *children, **fields):
    return {"type": "chain", "name": name, "children": list(children), **fields}


def line(message, channel="say", **fields):
    return {"channel": channel, "message": message, **fields}


def pack(library=(), chains=(), scheduled=()):
    made = {"format": 1, "kind": "export", "root": {"children": list(library)}}
    if chains:
        made.update(format=2, chains={"children": list(chains)})
    if scheduled:
        made.update(format=3, scheduled={"children": list(scheduled)})
    return copy.deepcopy(made)


SAMPLE = pack(chains=[folder("Test", chain(
    "Meta",
    macro("Formup", line("Form up at the camp", "map")),
    macro("Boss", line("Stack on tag", "squad")),
    map_ids=[1422]))])

INFO = {
    "id": "library-test", "name": "Library test", "description": "Two callouts to try the library.",
    "type": "metas", "language": "en", "tags": ["meta", "jade sea"], "author": "Some Player",
    "submitter": {"id": 1, "name": "some-player"}, "version": 1,
    "added": "2026-12-25T13:32:31Z", "updated": "2026-12-25T13:32:31Z",
    "official": False, "machine_translated": False,
}


def info(**changes):
    return {**copy.deepcopy(INFO), **changes}
