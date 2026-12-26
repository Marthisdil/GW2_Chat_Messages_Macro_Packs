# SPDX-License-Identifier: LGPL-3.0-only
"""Stands in for PackCheck.exe in the tests, with the same commands, files and exit codes.

A pack's file says how it answers: {"fake": "refuse"}, "change" (cleaned, so other bytes) or "crash".
Anything else passes unchanged, but as with the real one a mark is left out. "official" lists the official packs and refuses one called "bad-pack".
"""
import json
import sys
from pathlib import Path

import support  # noqa: F401 - the path to scripts/
from packlib import dump


def check(request, out):
    asked = json.loads(Path(request).read_bytes())
    assert set(asked) == {"pack", "name", "max_format"} and type(asked["max_format"]) is int
    pack = json.loads(Path(asked["pack"]).read_bytes())
    how = pack.get("fake")
    if how == "crash":
        print("PackCheck couldn't run: made up", file=sys.stderr)
        return 2
    errors = [f"{asked['name']}: refused at format {asked['max_format']}\n::error::x ##[error]"]
    result = {"ok": how != "refuse", "errors": errors if how == "refuse" else [], "cleaned": pack.get("fake_cleaned", []),
              "points": pack.get("fake_points", [])}
    Path(out, "result.json").write_text(json.dumps(result), encoding="utf-8")
    if how == "refuse":
        return 1
    pack.pop("pack", None)
    if how == "change":
        pack["changed"] = True
    Path(out, "pack.json").write_bytes(dump(pack))
    return 0


def official(packs):
    try:
        names = [info.parent.name for info in sorted(Path(packs).glob("*/info.json"))
                 if json.loads(info.read_bytes())["official"]]
    except ValueError:  # the real one reads every info.json too
        return 2
    if not names:
        return 2
    print("::error::" + " ".join(names))
    return 1 if "bad-pack" in names else 0


if __name__ == "__main__":
    sys.exit({"check": check, "official": official}[sys.argv[1]](*sys.argv[2:]))
