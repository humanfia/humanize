"""Says where what two sides did with a flow differs, and tells chance from it."""

from __future__ import annotations

import collections
import difflib
import json
import os.path
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

#: Which one of its kind something is, where the order they came in is a matter of time.
_WHICH = re.compile(r"<(agent|attempt|handle|hex|journal|secret|stamp|uuid|which) \d+>")
#: How much a run had spent as it was looked at now and then.
_SPENDING = re.compile(r'\{"event": "spending"')


#: A file left by a flow as its process exits, as is meant for the reason below.
AT_EXIT = "/left-at-exit"
#: Where the Rust daemon keeps what the agents of a run wrote to their errors, which the Python one
#: let onto the terminal of whoever started it.
_HOST_LOG = "/host.log"
#: How a run ended, which the Rust daemon writes there too: the last there is.
_ENDED = re.compile(r"^hmz-daemon: the epic ended .*", re.MULTILINE | re.DOTALL)
#: What a run had spent, where it spent nothing: whether that is known turns on whether an agent
#: still had a turn as it was asked.
_NOTHING = re.compile(r'"cost": 0\.0, (?="output_tokens": 0\b)')
#: What a turn cut off is told of with by the terminal, which is a matter of how far its agent had
#: got as it was: what for, where two limits are reached at once, and what its last line said.
_CUT = re.compile(r"^● (?:cutting the turn|turn cut) off: .*$", re.MULTILINE)
_SPENT = re.compile(r"^✻ input .*\n?", re.MULTILINE)

#: What the names of a flow's own records of the flows it ran end in, which is made up.
_BENEATH = re.compile(r"(epic\.[\w.-]+_)([0-9a-f]{6})(?=\.jsonl)")
#: What only time decides: how long a turn took, and how many turns were under way beside it.
_TIMES = re.compile(r"(✻ Worked for )\d+\w+(?: \d+\w+)*")
_BESIDE = re.compile(r" · conversation \d+ of \d+")

#: What is meant to differ, and what is compared instead, by the requirement.
MEANT = (
    # REQ-FLOW-027: params refused are told by path and message, without the values. In a file
    # of the flow's they may be quoted, and quoted again.
    (re.compile(r" \[type=\w+(?:, input_value=.*?, input_type=\w+)?\]"), ""),
    (
        re.compile(r"(?:\n|\\+n) *For further information visit https://errors\.pydantic\.dev/[^\s\"'\\]+"),
        "",
    ),
    (re.compile(r"\bparams=.*? is not an? (\w+) or a mapping"), r"params are no \1"),
    # The directories of a pool are named by what the daemon calls the pool, which for the one here
    # is by the epic too, whose own four of hexadecimal are what a name of forty has room for.
    (
        re.compile(
            r"\b(hmz-pool-[\w-]+?)-(?:<stamp(?: \d+)?>-[0-9a-f]+|\d+)-<hex(?: \d+)?>"
        ),
        r"\1",
    ),
    # What a flow keeps is its line's own, whose first epic is in its name: REQ-DAEMON-134 and
    # REQ-DAEMON-135.
    (
        re.compile(r"(\brefs/hmz/snapshots/)<stamp(?: \d+)?>(?:-[0-9a-f]{6})?/"),
        r"\1",
    ),
    (
        re.compile(
            r"(/(?:clones|scratch)/[^/\s\"']*?)-<stamp(?: \d+)?>(?:-[0-9a-f]*)?(?=-<hex)"
        ),
        r"\1",
    ),
    # What the roles of a run nothing can pick up remember goes with it, wherever that was.
    (
        re.compile(
            r"<root>/(?:state/hmz/sessions/hmz\.\w+|data/hmz/epics/[^\"'\\]+?/sessions)/\.memory\b"
        ),
        "<remembered>",
    ),
    (re.compile(r"\bparams are an? \w+, not an? (\w+) or a mapping"), r"params are no \1"),
    # What a flow leaves to be done as its process exits is done, which the Python daemon's was
    # ended without.
    (re.compile(r'^\["[\w/-]+", "at exit", "None"\]\n?', re.MULTILINE), ""),
    # A session nothing holds any more ends at once: the Python daemon held on to one that had
    # taken a single turn until the call it was of ended, by when its hook may be gone.
    (re.compile(r'^\["[\w/-]+", "session_end", .*\n?', re.MULTILINE), ""),
    # What the runtime went through before it raised an error is on no wire.
    (
        re.compile(
            r', "__(?:cause|context)__": \["(?:SessionError", "the turn was interrupted|'
            r'\w+Exceeded", "the turn (?:wrote|spent|ran) [^"]*)"\]'
        ),
        "",
    ),
)  # fmt: skip


def meant(said: dict[str, Any]) -> dict[str, Any]:
    """What came of a flow, without what is meant to differ and what is made up or timed."""
    numbered = _numbered(said["files"])
    logs = {key: one for key, one in said["files"].items() if key.endswith(_HOST_LOG)}
    if logs:
        files = {key: one for key, one in said["files"].items() if key not in logs}
        (how,) = {"ran", "resumed"} & {*said["told"]}
        ran = said["told"][how]
        heard = "".join(
            [ran["stdout"], *(_ENDED.sub("", one["text"]) for one in logs.values())]
        )
        said = {"told": {**said["told"], how: {**ran, "stdout": heard}}, "files": files}

    def without(value: Any) -> Any:
        match value:
            case dict():
                return {
                    numbered(key): without(one)
                    for key, one in value.items()
                    if not key.endswith(AT_EXIT)
                }
            case list():
                return [without(one) for one in value]
            case str():
                for pattern, put in MEANT:
                    value = pattern.sub(put, value)
                return numbered(_TIMES.sub(r"\1<some time>", value))
        return value

    return without(said)


def _numbered(files: dict[str, Any]) -> Callable[[str], str]:
    """What gives the records of flows run by a flow a number for what is made up in their names."""
    said = sorted(
        (match[1], json.dumps(one), match[2])
        for key, one in files.items()
        if (match := _BENEATH.search(key))
    )
    numbers = {made: str(number) for number, (_, _, made) in enumerate(said, 1)}

    def put(match: re.Match[str]) -> str:
        return f"{match[1]}<which {numbers.get(match[2], '?')}>"

    return lambda said: _BENEATH.sub(put, said)


def loosely(value: Any) -> Any:
    """What is left once it is said neither which nor in what order."""
    match value:
        case dict():
            found: dict[str, list[Any]] = {}
            for key, one in value.items():
                found.setdefault(_WHICH.sub(r"<\1>", key), []).append(loosely(one))
            return {
                key: some[0] if len(some) == 1 else sorted(some, key=json.dumps)
                for key, some in found.items()
            }
        case list():
            return [loosely(one) for one in value]
        case str():
            said = _NOTHING.sub("", _BESIDE.sub("", _WHICH.sub(r"<\1>", value)))
            if _CUT.search(said):
                said = _SPENT.sub("", _CUT.sub("● turn cut off", said))
            if "\n" not in said:
                return said
            return "\n".join(
                sorted(one for one in said.splitlines() if not _SPENDING.match(one))
            )
    return value


def differences(left: Any, right: Any, at: str = "") -> list[tuple[str, Any, Any]]:
    if isinstance(left, dict) and isinstance(right, dict):
        return [
            one
            for key in sorted({*left, *right})
            for one in differences(
                left.get(key, "<absent>"), right.get(key, "<absent>"), f"{at}/{key}"
            )
        ]
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        pairs = enumerate(zip(left, right, strict=True))
        return [one for n, pair in pairs for one in differences(*pair, f"{at}/{n}")]
    return [] if left == right else [(at, left, right)]


def _lines(value: Any) -> list[str]:
    said = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return said.splitlines()


def _apart(left: str, right: str) -> str:
    """Two lines from where they part to where they meet again."""
    head = len(os.path.commonprefix([left, right]))
    tail = len(os.path.commonprefix([left[head:][::-1], right[head:][::-1]]))
    cut = [
        one[max(0, head - 90) : len(one) - max(0, tail - 40)] for one in (left, right)
    ]
    return f"- {cut[0][:900]}\n    + {cut[1][:900]}"


def shown(found: list[tuple[str, Any, Any]]) -> str:
    """What differs, a line of each side beside the one of the other most like it."""
    said = []
    for at, left, right in found:
        said.append(f"  {at}")
        ours, theirs = _lines(left), _lines(right)
        gone = list(
            (collections.Counter(ours) - collections.Counter(theirs)).elements()
        )
        come = list(
            (collections.Counter(theirs) - collections.Counter(ours)).elements()
        )
        for one in gone[:12]:
            near = difflib.get_close_matches(one, come, 1, 0.5)
            if near:
                come.remove(near[0])
                said.append(f"    {_apart(one, near[0])}")
            else:
                said.append(f"    - {one[:900]}")
        said += [f"    + {one[:900]}" for one in come[:12]]
    return "\n".join(said)
