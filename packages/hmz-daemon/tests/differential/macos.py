"""What the daemon does on a Mac otherwise than on the Linux the goldens were recorded on.

Each difference is stated here with why, and what is there instead is held to too: a golden is
met on a Mac by all but these.
"""

from __future__ import annotations

import functools
import json
import re
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

HERE = sys.platform == "darwin"

#: What only Landlock, which most goldens were recorded under, has said of a fence.
_NO_TERMINALS = "Landlock holds this fence without pseudo-terminals"
#: The handle Linux has of a file, as a record says it of the file its lock is.
_HANDLE = re.compile(r', (\\*)"handle\1": \1"[^"\\]*:<hex \d+>\1"')
_HEX = re.compile(r"<hex (\d+)>")
_RECORD = re.compile(r"/told/(\d+)/records/(\d+)(?=/|$)")
#: The same, in what an agent is told of a conversation.
_NOTICED = re.compile(rf"^- [^\n]* \[notice\]: {_NO_TERMINALS}[^\n]*\n", re.MULTILINE)

_UNASKED = "a Mac cannot answer a program's paths, and asks nothing as an account that takes it"
_UNWATCHED = re.escape(
    "coganchor cog: nothing could supervise it: answering a program's paths"
    " needs Linux on x86-64 or aarch64"
)
_REFUSED = f"claude exited 1: {_UNWATCHED}"
_PATHS = (_UNASKED, f"claude would not say what it runs: {_REFUSED}")
_WORDS = "a Mac's grep and git say it in other words"
_LATIN = "a Mac's grep and git take text that is no UTF-8 the other way round"
_SETTINGS = (
    "a program of a Mac's own makes the directory of its settings in the home",
    r'(?!.*"name": "\.hmz").*"name": "Library".*',
)
_OWN = "a Mac answers no path of a CLI's, whose sessions stay in its own home"
_LINKED = "a Mac links the home of an agent to where its sessions are kept, and makes those first"
_KEYCHAIN = (
    "a Mac keeps the sign-in of a CLI in the keychain, which its fence lets it write"
)
_SCREENS = "a terminal of a Mac is /dev/ttysNNN"


def _where(cli: str, home: str) -> str:
    """A record whose every conversation of a CLI is in a home, and none with the record."""
    return f'(?!.*"where": "sessions/{cli}").*"where": "{home}".*'


#: What is told of the one turn of `lived-talks-*` that is of a named account.
_RECORDS = "/told/[23]/records"
_CHAT = "data/hmz/chats/<root>-project/<stamp 5>"
_TURN = "<agent 3>-codex@own-t-11"
_ROLLOUT = r"sessions/rollout-.*-t-11\.jsonl"
_TALKS = {
    # Codex says that it was refused three times, around how the turn begins and how it ends.
    f"{_RECORDS}/[357]/type": (_UNASKED, "printed"),
    f"{_RECORDS}/[357]/text": (_UNASKED, _UNWATCHED),
    f"{_RECORDS}/[357]/(?!type$|text$)[a-z]+": (_UNASKED, "<absent>"),
    f"{_RECORDS}/4/kind": (_UNASKED, "begins"),
    f"{_RECORDS}/4/text": (_UNASKED, "on with: another agent"),
    f"{_RECORDS}/6/kind": (_UNASKED, "ends"),
    f"{_RECORDS}/[468]/ident": (_UNASKED, ""),
    f"{_RECORDS}/6/text": (_UNASKED, ""),
    f"{_RECORDS}/8/kind": (_UNASKED, "failed"),
    f"{_RECORDS}/8/text": (_UNASKED, f"Command 'codex app-server' .*{_UNWATCHED}"),
    f"{_RECORDS}/9/text": (
        _UNASKED,
        f"That turn could not be taken: Command 'codex app-server' .*{_UNWATCHED}",
    ),
    "/told/[23]/stands/usage/usage/output_tokens": (_UNASKED, "0"),
    "/calls/2[35]/result/chats/3/spent/(output_)?tokens": (_UNASKED, "7"),
    f"/files/{_CHAT}/chat.jsonl/text": (
        _UNASKED,
        rf'(?!.*{re.escape(_TURN)}).*"event": "usage", "at": "<time>", "output_tokens": 0,.*',
    ),
    f"/files/{_CHAT}/sessions/codex/{_ROLLOUT}": (_UNASKED, "<absent>"),
    f"/calls/(29|31)/found/{_CHAT}/sessions/codex/{_ROLLOUT}": (_UNASKED, "<absent>"),
    f"/calls/(29|31)/found/run/hmz/backup/own/.*/{re.escape(_TURN)}(/.*)?": (
        _UNASKED,
        "<absent>",
    ),
    "/calls/(29|31)/found/data/hmz/chats/.*/sessions/claude/"
    "(file-history|plans|session-env|sessions|tasks|todos)": (
        _LINKED,
        "new, drwxr-xr-x",
    ),
    f"/calls/(29|31)/found/{_CHAT}/sessions/codex/"
    "(archived_sessions|shell_snapshots|thread-writer-locks)": (
        _LINKED,
        "new, drwxr-xr-x",
    ),
    "/calls/(29|31)/found/home/Library(/Keychains)?": (_KEYCHAIN, "new, drwx------"),
}

#: By case, a pattern of where to why, and of what is there on a Mac.
_MEANT: dict[str, dict[str, tuple[str, str]]] = {
    "accounts-asked": {
        "/calls/2/error": (_UNASKED, f".*{_REFUSED}.*"),
        "/calls/2/result": (_UNASKED, "<absent>"),
        "/calls/(3|5|7|11)/result/accounts/0/asked": (_UNASKED, ""),
        "/calls/(3|5|7|11)/result/accounts/0/models": (_UNASKED, r"\[\]"),
        "/calls/6/error/message": _PATHS,
        "/calls/(8|9|10)/result/concrete": (_UNASKED, "(?!.*claude@mine/).*"),
        "/calls/8/result/failed/1/why": (_UNASKED, _REFUSED),
        "/calls/9/result/failed": (
            _UNASKED,
            f'.*"account": "mine", "cli": "claude", "why": "{_REFUSED}".*',
        ),
    },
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
    "held-environments-of-a-chat": {
        "/calls/19/error/message": (_WORDS, "grep: parentheses not balanced")
    },
    "kept-nested": {
        "/calls/(6|11)/result/sessions/[01]/where": (_OWN, "<root>/home/.nested"),
        "/told/[01]/records/2/kept": (_OWN, "<root>/home/.nested"),
        "/files/.*/chat.jsonl/text": (_OWN, _where("nested", "<root>/home/.nested")),
        r"/files/.*/sessions/nested/own/sessions/nested-[12]\.jsonl": (
            _OWN,
            "<absent>",
        ),
    },
    **{f"lived-talks-{one}": _TALKS for one in ("0-4-5", "0-5-0-beta-1", "3c92922b0")},
    **{
        f"whole-unforked-{how}": {
            "/files/.*/epic.jsonl/text": (
                _OWN,
                _where("mcode", "<root>/home/.minimax"),
            ),
            "/told/0/records/2/kept": (_OWN, "<root>/home/.minimax"),
            r"/files/.*/sessions/mcode/v2/sessions/.*/messages\.jsonl": (
                _OWN,
                "<absent>",
            ),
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


@functools.cache
def _machine() -> str:
    """The id of this machine, in capitals and with dashes on a Mac alone."""
    from homes import machine

    return machine()


def as_recorded(said: Any) -> Any:
    """What a side did on a Mac, by the names the same has on Linux."""
    match said:
        case dict():
            named = {
                as_recorded(one): as_recorded(value) for one, value in said.items()
            }
            if named.get("backend") == "seatbelt":
                named["backend"] = "landlock"
            if named.get("system") == "Darwin" and "machine" in named:
                named |= {"system": "Linux", "machine": "x86_64"}
            return named
        case list():
            return [as_recorded(one) for one in said]
        case str():
            said = said.replace('"backend": "seatbelt"', '"backend": "landlock"')
            return said.replace(_machine(), _machine().replace("-", "").lower())
    return said


def _unhandled(golden: Any) -> Any:
    """What was recorded, without the handles of files and what Landlock alone says in it."""
    match golden:
        case dict():
            named = {one: _unhandled(value) for one, value in golden.items()}
            if isinstance(held := named.get("held"), dict):
                held.pop("handle", None)
            return named
        case list():
            return [_unhandled(one) for one in golden]
        case str():
            return _NOTICED.sub("", _HANDLE.sub("", golden))
    return golden


def _refused(said: str) -> str:
    """What a fence refuses, as it is told of on a Mac: with another error, and `ls` ends 1."""
    said = re.sub(r"(Permission denied\\+n)2(?=\\+n)", r"\g<1>1", said)
    return said.replace("Permission denied", "Operation not permitted")


def _notices(records: list[Any]) -> Iterator[tuple[int, dict[str, Any], set[int]]]:
    """Each record with its place, and the numbers before its own of what Landlock alone said."""
    gone: set[int] = set()
    last = 0
    for at, one in enumerate(records):
        seq = one.get("seq")
        if isinstance(seq, int):
            if seq <= last:
                # Told again from there, or another run's, which are numbered from the start.
                gone = {before for before in gone if before < seq}
            last = seq
            if _is_landlocks(one):
                gone.add(seq)
        yield at, one, gone


def _is_landlocks(record: dict[str, Any]) -> bool:
    return record.get("kind") == "notice" and record["text"].startswith(_NO_TERMINALS)


def recorded(case: str, golden: dict[str, Any]) -> dict[str, Any]:
    """A golden, without what Linux alone says, and numbered as it is without.

    What an earlier hmz wrote was written on Linux, and is kept as it was.
    """
    without: set[int] = set()
    for sub in golden["told"]:
        kept = []
        for _, one, gone in _notices(sub["records"]):
            if _is_landlocks(one):
                without.add(one["seq"])
            elif isinstance(one.get("seq"), int):
                kept.append({**one, "seq": one["seq"] - len(gone)})
            else:
                kept.append(one)
        sub["records"] = kept
    asked = [call.get("params", {}).get("since") for call in golden["calls"]]
    stood = [sub.get("stands", {}).get("live") for sub in golden["told"]]
    for since in (*asked, *stood):
        if isinstance(since, dict) and isinstance(since.get("seq"), int):
            since["seq"] -= sum(seq <= since["seq"] for seq in without)
    said = json.dumps(golden if case.startswith("older-") else _unhandled(golden))
    if case == "worked-fenced":
        said = _refused(said)
    left = _left(said)
    return json.loads(
        _HEX.sub(lambda one: f"<hex {left.index(int(one[1])) + 1}>", said)
    )


def _left(said: str) -> list[int]:
    """Those left are the first, the second and so on, as they were."""
    return sorted({int(one) for one in _HEX.findall(said)})


def places(case: str, golden: dict[str, Any]) -> Callable[[str], str]:
    """Where what is at a place in :func:`recorded` is in the golden itself, and on Linux."""
    records = [
        [at for at, one, _ in _notices(sub["records"]) if not _is_landlocks(one)]
        for sub in golden["told"]
    ]
    left = _left(
        json.dumps(golden if case.startswith("older-") else _unhandled(golden))
    )

    def place(at: str) -> str:
        if told := _RECORD.match(at):
            of, one = int(told[1]), int(told[2])
            if one < len(records[of]):
                at = f"/told/{of}/records/{records[of][one]}{at[told.end() :]}"
        return _HEX.sub(lambda one: f"<hex {_were(left, int(one[1]))}>", at)

    return place


def _were(left: list[int], now: int) -> int:
    return left[now - 1] if now <= len(left) else now
