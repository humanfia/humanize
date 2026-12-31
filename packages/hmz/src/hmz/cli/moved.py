"""The commands of earlier releases that `hmz` has no more: hmz(1), "Commands that moved".

Most are a program's of their own now, or another command's: the line that does the same is said,
and nothing is started. Two go on for one minor release more, since what runs them is not somebody
who reads that: clients of earlier releases run `hmz connector stdio` on the machines they reach,
and the login services of earlier releases run `hmz serve`. This process becomes the program that
each is now.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import shlex
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Final

from .parsing import HELP, SWITCHES, asks_help, leading
from .tree import INTERRUPTED, REFUSED, UNREAD

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

__all__ = ["MOVED", "reads"]

#: The commands there were.
MOVED: Final = ("web", "ctl", "service", "connector", "serve")

#: How a line ends that had to become a program there is none of.
_ABSENT: Final = 4

#: The code of a line that cannot be read, and that of what is refused here, under `--json`.
_BAD: Final = 400
_OWN: Final = 0

#: The options every command took, which `hmz-connector stdio` takes none of.
_OURS: Final = ("--no-color", "-q", "--quiet", "-v", "--verbose")

#: What follows `stdio` where it is this machine's controller that is reached.
_HERE: Final[tuple[list[str], ...]] = ([], ["--route", "unix:"], ["--route=unix:"])

#: The help of `hmz connector stdio` where the program is still to be fetched: asked for by a
#: client that wants to know whether this `hmz` has the command, and does not wait for a download.
_STDIO_HELP: Final = """\
usage: hmz-connector stdio [--route ROUTE]

Bridge stdin/stdout to a local or remote controller.

options:
  --route ROUTE  destination route (unix:[PATH], tcp://HOST:PORT, ssh://...,
                 wsl[:DISTRO], p2p)
  -h, --help     show this help
"""


def reads(head: str, before: Sequence[str], rest: Sequence[str]) -> int:
    """Reads a line of a command there was.

    Args:
      head: The command, one of :data:`MOVED`.
      before: The options given before it.
      rest: What followed it.

    Returns:
      What it exits with: two, but for the two that go on, which end as the program they become.
    """
    asked = [*before, *(rest[: rest.index("--")] if "--" in rest else rest)]
    quiet = any(one in asked for one in ("-q", "--quiet", "--json"))
    given, words = _parted(rest)
    under = words[0] if words and not words[0].startswith("-") else ""
    if head == "serve":
        return _becomes("hmz-daemon", "serve", [*before, *rest], quiet=quiet)
    after = [*before, *given, *words[1 if under else 0 :]]
    if head == "connector" and under == "stdio":
        return _becomes("hmz-connector", "stdio", _passed_on(after), quiet=quiet)
    return _said(head, under, after)


def _parted(rest: Sequence[str]) -> tuple[list[str], list[str]]:
    """The options every command took that a line begins with, and what is left of it."""
    try:
        return leading(rest)
    except ValueError:
        return [], list(rest)


def _without(words: Sequence[str], options: Collection[str]) -> list[str]:
    """What of a line another program takes too: all but these options."""
    end = words.index("--") if "--" in words else len(words)
    return [one for one in words[:end] if one not in options] + list(words[end:])


def _said(head: str, under: str, after: list[str]) -> int:
    """Says the line that does the same now, and starts nothing."""
    command = f"hmz {head} {under}".rstrip()
    program, line, hint = _now(head, under, after)
    told = f"this command has moved; run in its place: {shlex.join([program, *line])}"
    asked = after[: after.index("--")] if "--" in after else after
    if "--json" in asked:
        _document(_BAD, "; ".join(filter(None, (told, hint))))
        return UNREAD
    print(f"{command}: {told}", file=sys.stderr)
    if hint:
        print(f"{command}: {hint}", file=sys.stderr)
    return UNREAD


def _now(head: str, under: str, after: list[str]) -> tuple[str, list[str], str]:
    """What does now what a command did.

    Returns:
      The program, its arguments, and how to get it where it is not here: "" where it is.
    """
    if head == "web":
        hint = ""
        if shutil.which("hmz-web") is None:
            hint = "hmz-web is not on PATH; install it with: uv tool install hmz-web"
        return "hmz-web", _without(after, ("--json", "-y", "--yes")), hint
    if (head, under) == ("ctl", "runners"):
        return "hmz", ["remote", "runners", *after], ""
    if (head, under) == ("connector", "list"):
        return "hmz", ["doctor", *after], ""
    from hmz.sdk import frontend

    if head == "connector":
        found, hint = frontend.connector, frontend.CONNECTOR_HINT
        line = ["--help"]
        if under in ("tcp", "p2p"):
            line = [under, *_without(after, SWITCHES)]
        program = "hmz-connector"
    else:
        found, hint = frontend.daemon, frontend.daemon_hint()
        # `--json` is all that these take of what every command did, and `run` not even that.
        taken = _without(after, [one for one in SWITCHES if one != "--json"])
        if head == "service":
            line = ["service", *([under, *taken] if under else ["--help"])]
        elif under == "run":
            line = [under, *_without(after, SWITCHES)]
        else:
            line = [under, *taken] if under in ("status", "stop") else ["--help"]
        program = "hmz-daemon"
    if shutil.which(program) is not None:
        return program, line, ""
    if (at := found()) is not None:
        return str(at), line, ""
    return program, line, f"{program} is not installed; {hint}"


def _passed_on(words: list[str]) -> list[str]:
    """What of a line is `hmz-connector stdio`'s."""
    left: list[str] = []
    each = iter(words)
    for word in each:
        if word == "--":
            return [*left, word, *each]
        if word == "--route":
            left += [word, *itertools.islice(each, 1)]
        elif asks_help(word):
            left.append(word if word in HELP else "-h")
        elif word not in _OURS:
            left.append(word)
    return left


def _becomes(program: str, word: str, rest: list[str], *, quiet: bool) -> int:
    """Has this process become the program that a command is now.

    Args:
      program: `hmz-daemon` or `hmz-connector`.
      word: Its command, which is the one there was.
      rest: What it is given after that.
      quiet: Whether nothing is said of a fetch while it goes on.

    Returns:
      Four where there is no such program, one where it cannot be run; else never, but where a
      process cannot become another, which ends as the one it ran did.
    """
    from hmz.sdk import frontend

    from . import programs

    command = "hmz serve" if word == "serve" else f"hmz connector {word}"
    # Nobody may be there to read it, which is no reason not to go on.
    with contextlib.suppress(OSError, ValueError):
        if sys.stderr is not None:
            sys.stderr.write(
                f"{command}: run `{program} {word}` in its place; "
                "the next minor release has this command no more\n"
            )
            sys.stderr.flush()
    end = rest.index("--") if "--" in rest else len(rest)
    is_daemon = program == "hmz-daemon"
    if (
        not is_daemon
        and any(one in HELP for one in rest[:end])
        and programs.release() is not None
        and frontend.connector() is None
    ):
        print(_STDIO_HELP, end="")
        return 0
    why = ""
    path = None
    try:
        path = (programs.daemon if is_daemon else programs.connector)(quiet=quiet)
    except programs.Unfetched as missing:
        why = str(missing)
    if path is None:
        hint = frontend.daemon_hint() if is_daemon else frontend.CONNECTOR_HINT
        return _fails(
            command,
            f"{program} is not installed; {why or hint}",
            _ABSENT,
            as_json="--json" in rest[:end],
        )
    if not is_daemon and rest in _HERE:
        # It starts the controller, whose program may be missing where a setting named it alone.
        # Where that cannot be fetched, it looks where else it may be, and says that it is not.
        with contextlib.suppress(programs.Unfetched):
            programs.brings(quiet=quiet)
    env = dict(os.environ)
    # There is no Python beside it. Nobody's choice, and said to be none, so that what runs under
    # it is not told of it.
    if not env.get("HMZ_PYTHON") and (python := frontend.daemon_python()) is not None:
        env["HMZ_PYTHON_FOUND"] = python
    line = [str(path), word, *rest]
    try:
        if os.name == "posix":
            os.execve(line[0], line, env)  # noqa: S606
            return 0
        return subprocess.run(line, env=env, check=False).returncode
    except KeyboardInterrupt:
        return INTERRUPTED
    except OSError as failed:
        return _fails(command, f"failed to run {path}: {failed}", REFUSED)


def _document(code: int, message: str) -> None:
    print(json.dumps({"error": {"code": code, "message": message}}, ensure_ascii=False))


def _fails(command: str, message: str, status: int, *, as_json: bool = False) -> int:
    """Says why a program did not run, and returns `status`."""
    if as_json:
        _document(_OWN, message)
    else:
        print(f"{command}: {message}", file=sys.stderr)
    return status
