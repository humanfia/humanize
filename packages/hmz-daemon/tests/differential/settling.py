"""Replaces what no two runs share -- ids, times, paths -- by which one of its kind it is.

A value is replaced the same wherever it stands, so that one that should be another's still has
to be. Nothing is dropped: a number that is a time stays a number of its type.
"""

from __future__ import annotations

import datetime
import functools
import itertools
import os
import re
import socket
import subprocess
from typing import TYPE_CHECKING, Any

from sides import ORACLE, PYTHON, REPO, RUST

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

#: Members whose number is a time, a size of this machine, or the number of a process.
NUMBERS = {
    "at", "mono", "wall", "began", "updated", "started", "ended", "mtime", "seconds", "pid",
    "cpus", "memory", "fetched", "duration", "loads", "ino", "since", "rate",
    "elapsed",
}  # fmt: skip

#: Members that name a notice, by the millisecond it was made in: one is past what `SINCE` is.
NOTICES = {"id", "last", "after"}
SINCE = 10**12

_KINDS = (
    ("stamp", r"\d{8}T\d{6}(?:\.\d+)?Z(?:-[0-9a-f]{6,})?"),
    ("time", r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?"),
    ("uuid", r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"),
    ("secret", r"[a-z2-7]{4}(?:-[a-z2-7]{4}){7}"),
    # One of eight digits has no number in it once in two and a half thousand times.
    (
        "hex",
        r"(?<![0-9A-Za-z])(?:(?=[a-f]*[0-9])[0-9a-f]{8,64}|[a-f]{8,16})(?![0-9A-Za-z])",
    ),
    # Whose journal beside its caller's a flow called by another writes.
    ("journal", r"(?<=[\w-]_)[0-9a-f]{6}(?=\.jsonl)"),
    ("folder", r"(?<=nofolder/)tmp\w{8}|(?<=nofolder-)tmp\w{8}"),
    ("home", r"(?<=homes/)hmz\.\w{8}|(?<=/)hmz\.\w{8}(?= away)|(?<=')hmz\.\w{8}(?=')"),
    # A budget of whole minutes, which somebody set, says no seconds and stays as it is.
    # How long a run had gone on, and at what rate, as a side question is told of it.
    ("pace", r"(?<=elapsed_seconds: )[\d.]+|[\d.]+(?= out(?:put token\(s\))?/s)"),
    ("lasting", r"PT(?:\d+H)?(?:\d+M)?\d+(?:\.\d+)?S"),
)
#: The days that `runs.usage` counts back from the one it is asked on, at the most.
_DAYS = 365
#: How long something worked, as a list of chats or runs says it.
_WORKED = re.compile(r"\d+[dhms](?: ?\d+[dhms])*")
_WORDS = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _KINDS))
#: A number in the text of a file, under one of the names above.
_WRITTEN = re.compile(rf'("(?:{"|".join(sorted(NUMBERS))})": ?)(-?\d+\.\d+|-?\d+)')
#: What a record says of the file its lock is, whose kind of handle is its file system's.
_HELD = re.compile(r'("handle": ")\d+:(?=<hex )')
#: The end of a line and a quote, as they are and as they stand within JSON.
_END, _QUOTE = r"(?:\n|\\n)", r"(?:\"|\\\")"
_LINE = rf"(?:(?!{_END}).)*{_END}"
#: What a traceback says of code that is not of the script: the daemon's own, or its interpreter's.
_FRAMES = re.compile(
    rf"(?:  File {_QUOTE}(?!<root>)[^\"\\]*{_QUOTE}, line \d+, in {_LINE}(?:    {_LINE})*)+"
)
#: What Python's own asyncio leaves before what a script raised, none of it the script's: that a
#: run was started from no loop.
_LOOPLESS = re.compile(
    rf"Traceback \(most recent call last\):{_END}  <frames>{_END}"
    rf"RuntimeError: no running event loop{_END}{{2}}"
    rf"During handling of the above exception, another exception occurred:{_END}{{2}}"
)
#: What a journal knows the top call by, which a resumed epic always picks up: `flow/openrpc.json`
#: has it left out, and it is matched by nothing.
_TOP = re.compile(r'("parent":0,"digest":")[0-9a-f]*(")')

#: The interpreter of the environment that drivers are hosted in, which is the one it is made on.
_HOSTED = re.compile(
    r"<root>/data/hmz/python/[0-9a-f]{24}/hosts/[0-9a-f]{12}/bin/python"
)
#: Which pydantic says what a value is refused for: another with each lock file.
_PYDANTIC = re.compile(r"(?<=errors\.pydantic\.dev/)\d+\.\d+(?=/)")


@functools.cache
def _version(python: Path) -> str:
    """The version of an interpreter, as it says it itself."""
    said = "import platform; print(platform.python_version())"
    if not python.exists():
        return ""
    ran = subprocess.run(
        [python, "-I", "-c", said], capture_output=True, text=True, check=True
    )
    return ran.stdout.strip()


class _Settles:
    def __init__(
        self,
        on: Side,
        names: list[str],
        attempts: list[str],
        handles: list[str],
    ) -> None:
        self._seen: dict[str, str] = {}
        self._counts: dict[str, int] = {}
        self._own = [(str(on.root), "<root>"), (socket.gethostname(), "<host>")]
        # What the daemon calls it, which on a Mac is less than the whole.
        self._own.append((socket.gethostname().partition(".")[0], "<host>"))
        # A workspace's name on disk.
        self._own.append((re.sub(r"[^a-zA-Z0-9]", "-", str(on.root)), "<root>"))
        # What each side runs on. The oracle may be a link to the one of another worktree.
        for oracle in dict.fromkeys((ORACLE, ORACLE.resolve())):
            beside = (
                PYTHON if on.side == "rust" else oracle / ".venv/bin/python"
            ).parent
            self._own += [
                (str(beside / one), "<python>") for one in ("python3", "python")
            ]
            self._own.append((str(oracle), "<daemon>"))
        # The `coganchor` a daemon runs is the one beside it.
        for beside in dict.fromkeys((RUST.parent, RUST.resolve().parent)):
            self._own.append((str(beside / "coganchor"), "<coganchor>"))
        # Which version that is: another on each machine.
        runs_on = PYTHON if on.side == "rust" else ORACLE / ".venv/bin/python"
        self._version = _version(runs_on)
        self._own.append((str(REPO), "<repo>"))
        here = os.uname()
        machine = f"{here.sysname}-{here.release}-{here.machine}"
        self._own.append((machine, "<machine>"))
        # Where ssh keeps its connections, by whose they are.
        self._own.append((f"hmz-ssh-{os.getuid()}", "hmz-ssh-<uid>"))
        self._own.sort(key=lambda one: -len(one[0]))
        self._named = [
            *(("agent", one) for one in names),
            *(("attempt", one) for one in attempts),
            *(("handle", one) for one in handles),
        ]

    def _label(self, kind: str, value: str) -> str:
        if value not in self._seen:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            self._seen[value] = f"<{kind} {self._counts[kind]}>"
        return self._seen[value]

    def text(self, said: str) -> str:
        for own, called in self._own:
            said = said.replace(own, called)
        said = _PYDANTIC.sub("<version>", _HOSTED.sub("<python>", said))
        if self._version:
            said = re.sub(
                rf"(?<![\w.]){re.escape(self._version)}(?![\w.])", "<version>", said
            )
        said = _LOOPLESS.sub("", _FRAMES.sub(_framed, said))
        said = _TOP.sub(r"\1<top>\2", said)
        for kind, name in self._named:
            if name in said:
                said = said.replace(name, self._label(kind, name))
        said = _WRITTEN.sub(lambda one: one[1] + _number(one[2]), said)
        # A length of time is no name of anything, nor is a time to the second: which two of a run
        # are the same is chance.
        said = _WORDS.sub(
            lambda one: (
                f"<{one.lastgroup}>"
                if one.lastgroup in ("lasting", "pace", "time")
                else self._label(str(one.lastgroup), one[0])
            ),
            said,
        )
        return _HELD.sub(r"\1<int>:", said)

    def _stands(self, key: str) -> str:
        """Where a key stands among others: a name drawn by chance as it was first told of."""
        for name, label in self._seen.items():
            if label.startswith("<uuid ") and name in key:
                key = key.replace(name, f"{int(label[6:-1]):09}")
        return key

    def _as_one_machine(self, stored: list[Any]) -> list[Any]:
        """What several machines stored of one epic, in the order of the names it settles to.

        They are told of by the machine's name, the last first, and this one's is another on each.
        Those that are not are left as they are, to differ.
        """
        found: list[Any] = []
        for _, some in itertools.groupby(
            stored, lambda one: str(one.get("key", "")).rpartition("/")[2]
        ):
            told = list(some)
            keys = [str(one.get("key", "")) for one in told]
            if keys == sorted(keys, reverse=True):
                told.sort(key=lambda one: self.text(str(one.get("key", ""))))
            found += told
        return found

    def value(self, said: Any, key: str = "") -> Any:
        match said:
            case dict() if key == "facts":
                # What a machine has, which another has more or less of.
                return {one: f"<{type(said[one]).__name__}>" for one in sorted(said)}
            case dict():
                return {
                    self.text(one): self.value(said[one], one)
                    for one in sorted(said, key=self._stands)
                }
            case list():
                if key == "epics" and all(isinstance(one, dict) for one in said):
                    said = self._as_one_machine(said)
                return [self.value(one, key) for one in said]
            case str() if key in {"worked", "lasting"} and _WORKED.fullmatch(said):
                return "<lasting>"
            case str() if key == "day" and (ago := _ago(said)):
                return ago
            case str():
                return self.text(said)
            case bool() | None:
                return said
            case int() if key in NOTICES and said > SINCE:
                return self._label("notice", str(said))
            case int() | float() if key in NUMBERS:
                return f"<{type(said).__name__}>"
        return said


def today() -> datetime.date:
    """The day it is, as both daemons count them."""
    return datetime.datetime.now(datetime.UTC).date()


def _ago(said: str) -> str:
    """How many days ago a day was, or nothing for what is none that is counted back from today."""
    try:
        ago = (today() - datetime.date.fromisoformat(said)).days
    except ValueError:
        return ""
    return f"<{ago} days ago>" if 0 <= ago < _DAYS else ""


def _framed(said: re.Match[str]) -> str:
    return "  <frames>" + ("\\n" if said[0].endswith("\\n") else "\n")


def _number(said: str) -> str:
    return "<float>" if "." in said else "<int>"


def are_shared(said: dict[str, Any], on: Side) -> bool:
    """Whether two runs drew one name for an agent, of which nothing says whose it is then.

    A name is given once by a process, and each half of the time is one of a few: two processes
    that run one after the other give the same now and then.
    """
    drawn: dict[str, object] = {}
    for sub in said["told"]:
        run: object = None
        for one in sub["records"]:
            names: list[str] = []
            if one.get("type") == "started":
                run = one.get("attempt") or one.get("began")
                names = [str(name) for name in one["names"].values()]
                if one.get("kind") == "chat" and one.get("resume"):
                    # It goes on by the name it has.
                    run = None
            elif one.get("type") == "opened":
                names = [one["agent"]]
            if run and any(drawn.setdefault(name, run) != run for name in names):
                return True
    return any(
        drawn.setdefault(name, run) != run for run, names in on.drawn for name in names
    )


def settled(said: dict[str, Any], on: Side) -> Any:
    """What a side did, as it is compared."""
    names: list[str] = []
    attempts: list[str] = []
    handles: list[str] = []
    for one in said["calls"]:
        result = one.get("result")
        if isinstance(result, dict) and result.get("attempt"):
            attempts.append(result["attempt"])
        if isinstance(result, dict) and result.get("handle"):
            handles.append(result["handle"])
        if isinstance(result, dict) and isinstance(result.get("names"), dict):
            given = (
                one if isinstance(one, list) else [one]
                for one in result["names"].values()
            )
            for name in itertools.chain.from_iterable(given):
                if name and name not in names:
                    names.append(name)
    for sub in said["told"]:
        for one in sub["records"]:
            if one.get("type") == "opened" and one["agent"] not in names:
                names.append(one["agent"])
            if one.get("type") == "started":
                names += [name for name in one["names"].values() if name not in names]
    names += [name for name in on.named if name not in names]
    settles = _Settles(on, names, attempts, handles)
    # The calls first: what is first named by an answer is numbered there.
    return {key: settles.value(one) for key, one in said.items()}
