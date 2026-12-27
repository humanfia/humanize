"""The credentials taken out of a line a CLI wrote, before anybody is told it.

Two kinds: what an account keeps in its variables, struck wherever it stands, and what is shaped as
a credential -- a key as its vendor mints it, what is signed into a URL, and a value whose name says
it is one. The shapes are those the daemon strikes out of an epic it exports, which
`packages/hmz-daemon/src/store/bundle/scrub.rs` states; one list of examples holds both to them.
"""

from __future__ import annotations

import bisect
import json
import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

__all__ = ["REDACTED", "Strikes"]

#: What stands where something was taken out.
REDACTED: Final = "[redacted]"

#: The fewest characters of a line of a value worth striking: `true` is a word.
_ENOUGH: Final = 8

#: The fewest characters of a value that JSON names as a credential.
_LEAST: Final = 4

#: Where a word begins: after no ASCII letter, or after an escape that ends in one, of JSON or of
#: a terminal; and where it ends.
_BEGINS: Final = r"(?:(?a:\b)|(?P<kept>\\(?:[bfnrt]|u[0-9A-Fa-f]{4})|\[[0-9;]*m))"
_ENDS: Final = r"(?:\b|(?a:\b))"

#: How deep in JSON written into JSON a value is looked for.
_DEEP: Final = 3

#: The names that say what follows them is a credential.
_NAMES: Final = "token|secret|api[_-]?key|password|credential"

#: The shapes of a credential. Of a match, `kept` and `after` are of what is around it.
_SHAPES: Final = tuple(
    re.compile(one)
    for one in (
        r"(?P<kept>//)[^/\s@\"'<>]+(?P<after>@)",
        (
            r"(?i)(?P<kept>[?&](?:[a-z0-9.-]+[_-])?"
            r"(?:access_token|token|api[_-]?key|key|secret|sig|signature|password|credential)=)"
            r"[^&\s\"'<>]*[^&\s\"'<>\\]"
        ),
        (
            rf"{_BEGINS}(?:sk|pk|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xai|xoxb|xoxp|hf)"
            rf"[-_][A-Za-z0-9_-]{{12,}}{_ENDS}"
        ),
        rf"{_BEGINS}AIza[A-Za-z0-9_-]{{16,}}{_ENDS}",
        (
            r"(?i)(?P<kept>(?:(?a:\b)|\\(?:[bfnrt]|u[0-9a-f]{4})|\[[0-9;]*m)"
            r"bearer(?:\s|\\[nrt])+)[A-Za-z0-9._~+/=-]{16,}"
        ),
        # `token`, never `tokens`: `input_tokens` is a count.
        rf"(?i)(?P<kept>(?:{_NAMES})=)[^\s\"',}}]{{3,}}[^\s\"',}}\\]",
    )
)

#: A JWT, which is found by its parts: tried wherever one might begin, a line of nothing but
#: beginnings would take the square of its length. Where one is followed by two more, where one
#: begins, and the whole of it from there.
_PARTS: Final = re.compile(
    r"(?<![A-Za-z0-9_-])"
    r"(?=[A-Za-z0-9_-]{11,}+\.[A-Za-z0-9_-]{8,}+\.[A-Za-z0-9_-]{8})"
)
_BEGUN: Final = re.compile(rf"{_BEGINS}eyJ")
_JWT: Final = re.compile(
    rf"eyJ[A-Za-z0-9_-]{{8,}}\.[A-Za-z0-9_-]{{8,}}\.[A-Za-z0-9_-]{{8,}}{_ENDS}"
)

#: A name that says so in JSON, to the quote that opens its value; the backslashes before each
#: quote are those of the JSON it is written into.
_NAMED: Final = re.compile(
    rf"(?i)\"[A-Za-z0-9_.-]*(?:{_NAMES})(?P<name>\\*)\"\s*:\s*(?P<value>\\*)\""
)
_QUOTED: Final = re.compile(r"(?<!\\)(\\*)\"")


class Strikes:
    """What strikes the credentials out of the lines of one session's CLI."""

    def __init__(self, values: Iterable[str]) -> None:
        """Of an account's variables, each line of a value being written on one of its own."""
        lines = {
            spelled
            for value in values
            for one in re.split(r"[\r\n]", value)
            # As it is, and without what is around it.
            for line in (one, one.strip())
            if len(line) >= _ENOUGH
            for spelled in _spellings(line)
        }
        self._values = sorted(lines)

    def struck(self, line: str) -> str:
        """The line, `[redacted]` in place of each credential.

        Each is found in the line as it was written, so that none is left in part where it runs
        into another.
        """
        said: list[str] = []
        done = 0
        for begins, ends in _joined(sorted(self._found(line))):
            said += (line[done:begins], REDACTED)
            done = ends
        return "".join((*said, line[done:]))

    def _found(self, line: str) -> Iterator[tuple[int, int]]:
        for value in self._values:
            at = line.find(value)
            while at >= 0:
                yield at, at + len(value)
                at = line.find(value, at + 1)
        for shape in _SHAPES:
            for one in shape.finditer(line):
                around = one.groupdict()
                kept, after = around.get("kept") or "", around.get("after") or ""
                yield one.start() + len(kept), one.end() - len(after)
        yield from _jwts(line)
        yield from _named(line)


def _spellings(value: str) -> set[str]:
    """Every way a value is written: as it is, and in JSON, that in JSON again, and so on."""
    every = last = {value}
    for _ in range(_DEEP):
        said = {
            json.dumps(one, ensure_ascii=ascii_)[1:-1]
            for one in last
            for ascii_ in (True, False)
        }
        # As Go writes it too, safe within HTML.
        html = {
            one.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            for one in said
        }
        last = (said | html) - every
        every = every | last
    return every


def _jwts(line: str) -> Iterator[tuple[int, int]]:
    """The JWTs of a line."""
    parts = [one.start() for one in _PARTS.finditer(line)]
    begun = [one.end() - 3 for one in _BEGUN.finditer(line)] if parts else []
    # Each beginning once, however many parts stand before it: one that fails is read to its end.
    for first in sorted({bisect.bisect_left(begun, at) for at in parts}):
        if first < len(begun) and (one := _JWT.match(line, begun[first])):
            yield one.span()


def _joined(found: Iterable[tuple[int, int]]) -> Iterator[tuple[int, int]]:
    """Spans in order, those that overlap as one."""
    last: tuple[int, int] | None = None
    for begins, ends in found:
        if last is not None and begins < last[1]:
            last = last[0], max(last[1], ends)
            continue
        if last is not None:
            yield last
        last = begins, ends
    if last is not None:
        yield last


def _named(line: str) -> Iterator[tuple[int, int]]:
    """The values JSON names as credentials, each to the quote that closes it."""
    at = 0
    while one := _NAMED.search(line, at):
        at = one.end()
        if len(one["name"]) != len(one["value"]):
            continue
        begins, at = at, _closes(line, at, len(one["value"]))
        if at - begins >= _LEAST:
            yield begins, at


def _closes(line: str, begins: int, deep: int) -> int:
    """Where a JSON string ends, its delimiters `deep` backslashes and a quote.

    A quote within it has more before it, and a backslash of its own a whole number of pairs.
    """
    for one in _QUOTED.finditer(line, begins):
        if len(one[1]) % (2 * (deep + 1)) == deep:
            return one.end() - 1 - deep
    return len(line)
