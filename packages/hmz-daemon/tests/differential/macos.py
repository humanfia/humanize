"""What the daemon does on a Mac otherwise than on the Linux the goldens were recorded on.

Each difference is stated here with why, and what is there instead is held to too: a golden is
met on a Mac by all but these.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

HERE = sys.platform == "darwin"

#: What only Landlock, which most goldens were recorded under, has said of a fence.
_NO_TERMINALS = "Landlock holds this fence without pseudo-terminals"
#: The handle Linux has of a file, as a record says it of the file its lock is.
_HANDLE = re.compile(r', (\\*)"handle\1": \1"[^"\\]*:<hex \d+>\1"')
_HEX = re.compile(r"<hex (\d+)>")

_PATHS = (
    "a Mac cannot answer a program's paths, and asks nothing as an account that takes it",
    re.escape(
        "claude would not say what it runs: claude exited 1: coganchor cog: nothing could"
        " supervise it: answering a program's paths needs Linux on x86-64 or aarch64"
    ),
)
_WORDS = "a Mac's grep and git say it in other words"
_LATIN = "a Mac's grep and git take text that is no UTF-8 the other way round"
_SETTINGS = (
    "a program of a Mac's own makes the directory of its settings in the home",
    r'(?!.*"name": "\.hmz").*"name": "Library".*',
)
_OWN = "a Mac answers no path of a CLI's, whose sessions stay in its own home"
_SCREENS = "a terminal of a Mac is /dev/ttysNNN"

#: By case, a pattern of where to why, and of what is there on a Mac.
_MEANT: dict[str, dict[str, tuple[str, str]]] = {
    "accounts-kept": {"/calls/5/error/message": _PATHS},
    "accounts-refused": {"/calls/24/error/message": _PATHS},
    "desk-files": {"/calls/(13|20)/found/entries": _SETTINGS},
    "desk-outside": {
        "/calls/45/found/error/message": (_WORDS, "grep: parentheses not balanced"),
        "/calls/46/found/error/message": (
            _WORDS,
            re.escape("grep: brackets ([ ]) not balanced"),
        ),
    },
    "desk-searched-in-a-repository": {
        "/calls/6/found/matches": (_LATIN, r'(?!.*"latin").*"b:1:c\.txt".*'),
        "/calls/12/found/error/message": (
            _WORDS,
            re.escape("fatal: -e option, '(': parentheses not balanced"),
        ),
    },
    "desk-searched-in-no-repository": {
        "/calls/[456]/found/matches": (_LATIN, r'.*"b:1:c\.txt".*"latin".*'),
        "/calls/12/found/error/message": (_WORDS, "grep: parentheses not balanced"),
    },
    **{
        f"whole-unforked-{how}": {
            r"/files/.*/sessions/mcode/v2/sessions/.*/messages\.jsonl": (
                _OWN,
                "<absent>",
            )
        }
        for how in ("cli-killed", "driver-killed", "given-up")
    },
    "worked-derives": {
        "/told/0/records/2/result/45/1/1": ("a Mac's wc pads what it counts", " +1\n")
    },
    "worked-terminals": {
        f"/calls/22/found/{at}": (
            _SCREENS,
            re.escape(f'["{where}|25 90|xterm-256color|/dev/tty"]'),
        )
        for at, where in enumerate(
            ("<root>/project", "<root>/tree", "<root>/project/sub")
        )
    },
}


def declared(case: str) -> list[str]:
    """What is stated of a case, each of which is to be there."""
    return list(_MEANT.get(case, {}))


def meant(case: str, at: str, here: object) -> tuple[str, str] | None:
    """Which pattern says what differs on a Mac, and why it does; None where it is not to."""
    said = here if isinstance(here, str) else json.dumps(here, ensure_ascii=False)
    for pattern, (why, says) in _MEANT.get(case, {}).items():
        if re.fullmatch(pattern, at) and re.fullmatch(says, said, re.DOTALL):
            return pattern, why
    return None


def as_recorded(said: Any) -> Any:
    """What a side did on a Mac, by the names the same has on Linux."""
    match said:
        case dict():
            named = {one: as_recorded(value) for one, value in said.items()}
            if named.get("backend") == "seatbelt":
                named["backend"] = "landlock"
            if named.get("system") == "Darwin" and "machine" in named:
                named |= {"system": "Linux", "machine": "x86_64"}
            return named
        case list():
            return [as_recorded(one) for one in said]
        case str():
            return said.replace('"backend": "seatbelt"', '"backend": "landlock"')
    return said


def _unhandled(golden: Any) -> Any:
    """What was recorded, without the handles of files."""
    match golden:
        case dict():
            named = {one: _unhandled(value) for one, value in golden.items()}
            if isinstance(held := named.get("held"), dict):
                held.pop("handle", None)
            return named
        case list():
            return [_unhandled(one) for one in golden]
        case str():
            return _HANDLE.sub("", golden)
    return golden


def _refused(said: str) -> str:
    """What a fence refuses, as it is told of on a Mac: with another error, and `ls` ends 1."""
    said = re.sub(r"(Permission denied\\+n)2(?=\\+n)", r"\g<1>1", said)
    return said.replace("Permission denied", "Operation not permitted")


def recorded(case: str, golden: dict[str, Any]) -> dict[str, Any]:
    """A golden, without what Linux alone says, and numbered as it is without.

    What an earlier hmz wrote was written on Linux, and is kept as it was.
    """
    without: set[int] = set()
    for sub in golden["told"]:
        gone: set[int] = set()
        kept, last = [], 0
        for one in sub["records"]:
            seq = one.get("seq")
            if not isinstance(seq, int):
                kept.append(one)
                continue
            if seq <= last:
                # Told again from there, or another run's, which are numbered from the start.
                gone = {before for before in gone if before < seq}
            last = seq
            if one.get("kind") == "notice" and one["text"].startswith(_NO_TERMINALS):
                gone.add(seq)
                without.add(seq)
                continue
            kept.append({**one, "seq": seq - len(gone)})
        sub["records"] = kept
    for call in golden["calls"]:
        since = call.get("params", {}).get("since")
        if isinstance(since, dict) and isinstance(since.get("seq"), int):
            since["seq"] -= sum(seq <= since["seq"] for seq in without)
    said = json.dumps(golden if case.startswith("older-") else _unhandled(golden))
    if case == "worked-fenced":
        said = _refused(said)
    # Those left are the first, the second and so on, as they were.
    left = sorted({int(one) for one in _HEX.findall(said)})
    return json.loads(
        _HEX.sub(lambda one: f"<hex {left.index(int(one[1])) + 1}>", said)
    )
