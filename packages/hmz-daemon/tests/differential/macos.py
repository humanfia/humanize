"""What the daemon does on a Mac otherwise than on the Linux the goldens were recorded on.

Each difference is stated here with why, and what is there instead is held to too: a golden is
met on a Mac by all but these.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from typing import Any

HERE = sys.platform == "darwin"

#: What only Landlock, which most goldens were recorded under, has said of a fence.
_NO_TERMINALS = "Landlock holds this fence without pseudo-terminals"
#: What a record says of the file its lock is, with none of the handles Linux has of a file.
_HELD = re.compile(r'("held": \{"ino": (\d+))\}')

_PATHS = (
    "a Mac cannot answer a program's paths, and asks nothing as an account that takes it",
    re.escape(
        "claude would not say what it runs: claude exited 1: coganchor cog: nothing could"
        " supervise it: answering a program's paths needs Linux on x86-64 or aarch64"
    ),
)
_WORDS = "a Mac's grep and git say it in other words"
_LATIN = "a Mac's grep and git take text that is no UTF-8 the other way round"
_STORES = (
    "the fence of a Mac makes each store it protects that is missing",
    r'.*"name": "\.hmz".*"name": "Library".*',
)
_SCREENS = "a terminal of a Mac is /dev/ttysNNN"

#: By case, a pattern of where to why, and of what is there on a Mac.
_MEANT: dict[str, dict[str, tuple[str, str]]] = {
    "accounts-kept": {"/calls/5/error/message": _PATHS},
    "accounts-refused": {"/calls/24/error/message": _PATHS},
    "desk-files": {"/calls/(13|20)/found/entries": _STORES},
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


def meant(case: str, at: str, here: object) -> str | None:
    """Why something differs on a Mac, or None where it is not to."""
    said = here if isinstance(here, str) else json.dumps(here, ensure_ascii=False)
    for pattern, (why, says) in _MEANT.get(case, {}).items():
        if re.fullmatch(pattern, at) and re.fullmatch(says, said, re.DOTALL):
            return why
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
            said = said.replace('"backend": "seatbelt"', '"backend": "landlock"')
            return _HELD.sub(_handled, said)
    return said


def _handled(held: re.Match[str]) -> str:
    handle = hashlib.sha256(held[2].encode()).hexdigest()[:16]
    return f'{held[1]}, "handle": "1:{handle}"}}'


def recorded(golden: dict[str, Any]) -> dict[str, Any]:
    """A golden, without what Landlock alone says, and numbered as it is without."""
    without: set[int] = set()
    for sub in golden["told"]:
        gone = {
            one["seq"]
            for one in sub["records"]
            if one.get("kind") == "notice" and one["text"].startswith(_NO_TERMINALS)
        }
        kept = [one for one in sub["records"] if one.get("seq") not in gone]
        for one in kept:
            if isinstance(one.get("seq"), int):
                one["seq"] -= sum(seq < one["seq"] for seq in gone)
        sub["records"] = kept
        without |= gone
    for call in golden["calls"]:
        since = call.get("params", {}).get("since")
        if isinstance(since, dict) and isinstance(since.get("seq"), int):
            since["seq"] -= sum(seq <= since["seq"] for seq in without)
    return golden
