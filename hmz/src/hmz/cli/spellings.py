"""The spellings of the release before this one that changed, each with what it is now.

An old spelling is a whole line of words after `hmz`, `hosts list` say, and is taken as its
new spelling is: the words after it are read by the new command, which does what is asked and
ends as it ends. One line on standard error says so first, but where the line asks for what a
program reads (`--json`, `--events`), whose standard error says nothing it does not have to.
An old group named alone is its new group; under an old group only the commands it had are
taken, never one that only its new group has. Nothing offers an old spelling -- no help,
`hmz help --json`, completion script or skill -- and the next release takes none of them, which
is why they are written here, apart from the commands, rather than beside them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["OLD", "Unlisted", "machine", "notice", "respelled"]

#: Each old spelling, by its words after `hmz`, and its new one.
OLD: Final[dict[tuple[str, ...], tuple[str, ...]]] = {
    ("accounts",): ("account",),
    ("accounts", "add"): ("account", "add"),
    ("accounts", "copy"): ("account", "copy"),
    ("accounts", "correct"): ("account", "correct"),
    ("accounts", "list"): ("account", "list"),
    ("accounts", "models"): ("account", "models"),
    ("accounts", "remove"): ("account", "rm"),
    ("accounts", "ways"): ("account", "ways"),
    ("ai", "forget"): ("ai", "rm"),
    ("ai", "new"): ("ai", "start"),
    ("btw",): ("aside",),
    ("btw", "ask"): ("aside", "ask"),
    ("btw", "leave"): ("aside", "leave"),
    ("btw", "list"): ("aside", "list"),
    ("btw", "sessions"): ("aside", "sessions"),
    ("btw", "show"): ("aside", "show"),
    ("chat", "delete"): ("chat", "rm"),
    ("daemon", "secrets"): ("secret",),
    ("daemon", "secrets", "generate"): ("secret", "create"),
    ("daemon", "secrets", "list"): ("secret", "list"),
    ("daemon", "secrets", "revoke"): ("secret", "revoke"),
    ("daemon", "secrets", "rotate"): ("secret", "rotate"),
    ("daemons",): ("remote",),
    ("daemons", "add"): ("remote", "add"),
    ("daemons", "list"): ("remote", "list"),
    ("daemons", "remove"): ("remote", "rm"),
    ("daemons", "show"): ("remote", "show"),
    ("env", "cat"): ("env", "read"),
    ("env-drivers",): ("driver", "env"),
    ("env-drivers", "install"): ("driver", "env", "install"),
    ("env-drivers", "list"): ("driver", "env", "list"),
    ("env-drivers", "remove"): ("driver", "env", "rm"),
    ("env-drivers", "show"): ("driver", "env", "show"),
    ("exec",): ("run",),
    ("flows",): ("flow",),
    ("flows", "backends"): ("flow", "backends"),
    ("flows", "check"): ("flow", "check"),
    ("flows", "fork"): ("flow", "fork"),
    ("flows", "list"): ("flow", "list"),
    ("flows", "setup"): ("flow", "setup"),
    ("flows", "show"): ("flow", "show"),
    ("flowverses",): ("flowverse",),
    ("flowverses", "add"): ("flowverse", "add"),
    ("flowverses", "fetch"): ("flowverse", "fetch"),
    ("flowverses", "install"): ("flow", "install"),
    ("flowverses", "list"): ("flowverse", "list"),
    ("flowverses", "remove"): ("flowverse", "rm"),
    ("flowverses", "show"): ("flowverse", "show"),
    ("flowverses", "uninstall"): ("flow", "rm"),
    ("harness-drivers",): ("driver", "harness"),
    ("harness-drivers", "install"): ("driver", "harness", "install"),
    ("harness-drivers", "list"): ("driver", "harness", "list"),
    ("harness-drivers", "remove"): ("driver", "harness", "rm"),
    ("harness-drivers", "show"): ("driver", "harness", "show"),
    ("hosts",): ("host",),
    ("hosts", "detach"): ("host", "detach"),
    ("hosts", "list"): ("host", "list"),
    ("hosts", "open"): ("host", "open"),
    ("hosts", "stop"): ("host", "stop"),
    ("notices",): ("notice",),
    ("notices", "follow"): ("notice", "follow"),
    ("notices", "list"): ("notice", "list"),
    ("nous", "clear"): ("nous", "rm"),
    ("runs",): ("epic",),
    ("runs", "export"): ("epic", "export"),
    ("runs", "import"): ("epic", "import"),
    ("runs", "list"): ("epic", "list"),
    ("runs", "show"): ("epic", "show"),
    ("runs", "span"): ("epic", "span"),
    ("runs", "timeline"): ("epic", "timeline"),
    ("runs", "trace"): ("epic", "trace"),
    ("runs", "usage"): ("epic", "usage"),
    ("runtimes",): ("runtime",),
    ("runtimes", "add"): ("runtime", "add"),
    ("runtimes", "check"): ("runtime", "check"),
    ("runtimes", "discover"): ("runtime", "discover"),
    ("runtimes", "drivers"): ("runtime", "drivers"),
    ("runtimes", "import"): ("runtime", "import"),
    ("runtimes", "list"): ("runtime", "list"),
    ("runtimes", "remove"): ("runtime", "rm"),
    ("runtimes", "show"): ("runtime", "show"),
    ("skills",): ("skill",),
    ("skills", "add"): ("skill", "add"),
    ("skills", "list"): ("skill", "list"),
    ("skills", "remove"): ("skill", "rm"),
    ("skills", "show"): ("skill", "show"),
    ("workspaces",): ("workspace",),
    ("workspaces", "add"): ("workspace", "add"),
    ("workspaces", "browse"): ("workspace", "browse"),
    ("workspaces", "complete"): ("workspace", "complete"),
    ("workspaces", "forget"): ("workspace", "forget"),
    ("workspaces", "list"): ("workspace", "list"),
}

#: The options of a line that asks for what a program reads, under which nothing is noticed.
_MACHINE: Final = frozenset({"--json", "--events"})


class Unlisted(Exception):  # noqa: N818 -- named for what happened
    """An old group named with a command it never had."""

    def __init__(self, old: tuple[str, ...], word: str) -> None:
        super().__init__(old, word)
        self.old = old
        self.word = word


def respelled(words: Sequence[str]) -> tuple[list[str], tuple[str, ...] | None]:
    """A line with the old spelling it begins with made new, and that old spelling.

    Args:
      words: The words after `hmz`.

    Returns:
      The line as its new spelling takes it, and the old spelling it began with; the line as it
      is, and None, where it begins with none.

    Raises:
      Unlisted: If it names an old group and then a command that group never had.
    """
    longest = max(map(len, OLD), default=0)
    for size in range(min(len(words), longest), 0, -1):
        old = tuple(words[:size])
        if old in OLD:
            rest = list(words[size:])
            grouped = any(len(one) > size and one[:size] == old for one in OLD)
            if grouped and rest and not rest[0].startswith("-"):
                raise Unlisted(old, rest[0])
            return [*OLD[old], *rest], old
    return list(words), None


def machine(words: Sequence[str]) -> bool:
    """Whether a line asks for what a program reads: `--json` or `--events` as an option.

    Args:
      words: The words after `hmz`; whatever follows a `--` is no option.
    """
    given = words[: words.index("--")] if "--" in words else words
    return not _MACHINE.isdisjoint(given)


def notice(old: tuple[str, ...]) -> str:
    """What is said on standard error of an old spelling: it, and its new one.

    Args:
      old: The old spelling.
    """
    from hmz.words import t

    return t(
        "`{old}` is now `{new}`; the old spelling goes in the next release.",
        old=" ".join(("hmz", *old)),
        new=" ".join(("hmz", *OLD[old])),
    )
