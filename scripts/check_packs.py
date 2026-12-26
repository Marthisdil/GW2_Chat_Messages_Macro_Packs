# SPDX-License-Identifier: LGPL-3.0-only
"""Checks every pack in packs/ again, as it is there. For the "packs" job of tests.yml.

    py scripts/check_packs.py <PackCheck.exe> [<packs folder>]

Exit code: 0 = all fine, 1 = problems (printed). An error means that PackCheck couldn't run.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from packlib import PackError, check_info, marked

ROOT = Path(__file__).resolve().parent.parent
SECONDS = 60  # for one run of PackCheck
NOT_MADE = "pack.json isn't the file PackCheck makes of it, with this pack's mark"


def load_pin() -> dict:
    """The addon's commit PackCheck is built from, and the newest format the released addon reads."""
    return json.loads((ROOT / "scripts" / "pack_check_pin.json").read_bytes())


def check_packs(command: list[str], packs: Path, max_format: int) -> list[str]:
    """What's wrong with the packs. command starts PackCheck."""
    problems, official = [], False
    for folder in sorted(path for path in packs.iterdir() if path.is_dir()):
        try:
            info = read_info(folder)
            official = official or info["official"]
            found = _check_pack(command, folder / "pack.json", info, max_format)
        except PackError as error:
            found = [str(error)]
        problems += [f"{folder.name}: {one}" for one in found]
    # Without an official pack, or with a broken info.json, PackCheck can't run this.
    if official and not problems:
        run = _run(command, "official", str(packs))
        if run.returncode:
            problems.append("The rules for official packs: " + run.stdout.strip())
    return problems


def read_info(folder: Path) -> dict:
    for name in ("info.json", "pack.json"):
        if not (folder / name).is_file():
            raise PackError(f"{name} is missing")
    try:
        info = json.loads((folder / "info.json").read_bytes())
    except (ValueError, RecursionError):
        raise PackError("info.json isn't JSON") from None
    check_info(info)
    if info["id"] != folder.name:
        raise PackError("info.json has another id")
    return info


def _check_pack(command: list[str], pack: Path, info: dict, max_format: int) -> list[str]:
    data = pack.read_bytes()
    result, made = run_check(command, data, info["name"], max_format)
    if made is None:
        return result["errors"]
    return [] if is_made(data, made, info) else [NOT_MADE]


def is_made(data: bytes, made: bytes, info: dict) -> bool:
    """Whether a pack.json is, byte for byte, the file PackCheck made with the mark of info.json."""
    return data == marked(made, info)


def run_check(command: list[str], data: bytes, name: str, max_format: int) -> tuple[dict, bytes | None]:
    """PackCheck's result for a file, and the pack it makes of it: None when it's refused."""
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp)
        request, sent = out / "request.json", out / "sent.json"
        sent.write_bytes(data)
        request.write_text(json.dumps({"pack": str(sent), "name": name, "max_format": max_format}), encoding="utf-8")
        refused = _run(command, "check", str(request), str(out)).returncode
        result = json.loads((out / "result.json").read_bytes())
        return result, None if refused else (out / "pack.json").read_bytes()


def _run(command: list[str], *arguments: str) -> subprocess.CompletedProcess:
    run = subprocess.run([*command, *arguments], capture_output=True, timeout=SECONDS,
                         encoding="utf-8", errors="replace")
    if run.returncode not in (0, 1):
        raise RuntimeError(f"PackCheck couldn't run ({run.returncode}): {for_log(run.stderr)}")
    return run


def for_log(text: str) -> str:
    """One line that GitHub can't take for a command, whatever a pack wrote into it."""
    return "- " + ascii(text)[1:-1].replace("##[", "#\\x23[")


def main(arguments: list[str]) -> int:
    packs = Path(arguments[1]) if len(arguments) > 1 else ROOT / "packs"
    problems = check_packs([arguments[0]], packs, load_pin()["max_format"])
    for problem in problems:
        print(for_log(problem))
    count = sum(path.is_dir() for path in packs.iterdir())
    print(f"{count} packs, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
