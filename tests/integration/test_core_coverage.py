"""Whatever a daemon does, a program can ask for and a command line can type.

`protocol/daemon/openrpc.json` says every method a daemon serves. Each is named by one family
of the SDK, which is what makes it something a program can do with names and types; and each is
called by at least one declared command, which is what makes it something a person, a script
or an agent can do from a shell -- but for the few written down here, each with why no command
is the place for it. And every command there is has its line of the reference; its page of the
protocol is held to it by test_core_cli_pages.py.
"""

from __future__ import annotations

import inspect
import json
import pkgutil
from collections import Counter
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

import hmz.sdk.client
import hmz.sdk.families
from hmz import cli
from hmz.cli import tree
from hmz.sdk.families import Family

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.cli.tree import Command

ROOT = Path(__file__).resolve().parents[2]

#: What opens, cancels and describes a session itself: the client's own, under every call.
SESSION = {"session.hello", "session.cancel", "rpc.discover"}

#: What the daemon's own flow runners say as they dial it, which no client may.
INTERNAL = {"runners.hello"}

#: The methods no declared command calls, and why none does.
UNTYPED = {
    "flows.parse": (
        "reads one `-a` or `-e` as a run reads it, for a frontend's role forms and the SDK's "
        "`Hmz.read`; from a shell, `hmz run` reads its own line and is refused in the same words"
    ),
    "flows.params": (
        "checks a flow's params on the terminal interface's sheet before it is set; from a "
        "shell, `hmz run -p` and `hmz flow check` are refused in the same words"
    ),
    "epic.aside": (
        "which side conversation a frontend has open is state of a frontend that stays; a "
        "command that ends holds none, and `hmz aside` asks a side question through `btw.ask`"
    ),
    "epic.unaside": (
        "closes a side conversation of the frontend that opened it, which a command that "
        "ends never has open"
    ),
    "epic.unsay": (
        "withdraws a queued line by its live `waiting.queued` id from an attached frontend; "
        "a command that ends holds no live subscription"
    ),
    "hosts.env.read": (
        "`hmz env read` reads the same file through `env.read`, which also reads it whole "
        "against the etag it was first read with"
    ),
    "hosts.env.write": (
        "`hmz env write` writes the same file through `env.write`, against what was read"
    ),
    "accounts.preview": (
        "says where an account not made yet could be copied, for a frontend's form as it is "
        "filled in; from a shell, `hmz accounts add` makes the account, and `hmz accounts "
        "list --json` says where it can be copied"
    ),
    "runtimes.list": "deprecated compatibility alias for `machines.list`",
    "runtimes.set": "deprecated compatibility alias for `machines.set`",
    "runtimes.remove": "deprecated compatibility alias for `machines.remove`",
    "runtimes.drivers": "deprecated compatibility alias for `machines.drivers`",
    "runtimes.discover": "deprecated compatibility alias for `machines.discover`",
    "runtimes.check": "deprecated compatibility alias for `machines.check`",
    "hosts.open": (
        "starts the runner of a workspace that nobody is attached to yet, for the SDK and for a "
        "frontend about to attach; from a shell, `hmz chat start` and `hmz run start` start the "
        "one they need"
    ),
    "hosts.stop": (
        "closes a runner with all that it holds, from the terminal interface's list; from a "
        "shell, `hmz run stop` and `hmz chat stop` end what it holds, one by one"
    ),
    "hosts.detach": (
        "lets every frontend attached to a runner go, from the terminal interface's list; a "
        "command that ends stays attached to none"
    ),
    "nous.check": (
        "checks a nous on the terminal interface's form before `/settings` is saved; from a "
        "shell, `hmz nous set` is refused for the same reason in the same words"
    ),
    "hosts.env.grep": (
        "`hmz env search` searches the same environment through `env.search`"
    ),
    "runs.traced": (
        "a Chrome trace is a file a program gathers and opens in Perfetto, which "
        "`Epics.traced` of the SDK does; a person reads what each session did with "
        "`hmz epic trace` and `hmz epic timeline`"
    ),
    "runs.attempt": (
        "finds a start by the name its starter gave it, which only that program holds: "
        "`Epics.attempt` of the SDK asks it; a person finds an epic with `hmz epic list`"
    ),
    "runs.artifacts": (
        "lists the files an epic kept in its artifacts catalog for the web interface and "
        "the SDK (`Runs.artifacts`); from a shell, the files live under the epic directory"
    ),
    "runs.artifact": (
        "opens a file handle to stream one verified epic artifact over RPC for the web "
        "interface's preview/download endpoint and the SDK (`Runs.artifact`)"
    ),
}


def _served() -> set[str]:
    """Every method a daemon serves but the session's own."""
    document = json.loads(
        (ROOT / "protocol" / "daemon" / "openrpc.json").read_text("utf-8")
    )
    return {method["name"] for method in document["methods"]} - SESSION - INTERNAL


def _families() -> Iterator[type[Family]]:
    """Every family there is: each class of a module of the package that names methods."""
    for module in pkgutil.iter_modules(hmz.sdk.families.__path__):
        held = import_module(f"{hmz.sdk.families.__name__}.{module.name}")
        for _, one in inspect.getmembers(held, inspect.isclass):
            if (
                issubclass(one, Family)
                and one.__module__ == held.__name__
                and "METHODS" in vars(one)
            ):
                yield one


def _leaves(path: tuple[str, ...], command: Command) -> Iterator[tuple[str, Command]]:
    if not command.commands:
        yield " ".join(path), command
    for one in command.commands:
        yield from _leaves((*path, one.name), one)


def _typed() -> dict[str, list[str]]:
    """Each method some declared command calls, with the commands that call it."""
    calls: dict[str, list[str]] = {}
    for name, command in tree.commands().items():
        for line, leaf in _leaves((name,), command):
            for method in leaf.methods:
                calls.setdefault(method, []).append(line)
    return calls


def test_every_method_is_named_by_exactly_one_family() -> None:
    named = Counter(method for family in _families() for method in family.METHODS)

    assert not set(named) - _served(), "a family names a method no daemon serves"
    assert not _served() - set(named), "a method no family names"
    twice = {
        method: sorted(
            family.__name__ for family in _families() if method in family.METHODS
        )
        for method, count in named.items()
        if count > 1
    }
    assert not twice, "a method two families name"


def test_every_family_is_one_a_client_has() -> None:
    reached = {
        type(getattr(hmz.sdk.client.Client, name).func(None)).__name__
        for name, held in vars(hmz.sdk.client.Client).items()
        if hasattr(held, "func")
    }

    # `Harness` is under `client.chats.harness`, the one family reached through another.
    assert {family.__name__ for family in _families()} - reached == {"Harness"}


def test_every_method_is_called_by_a_declared_command_or_said_why_not() -> None:
    typed = _typed()

    assert not set(typed) - _served() - SESSION, (
        "a command calls a method nobody serves"
    )
    assert _served() - set(typed) == set(UNTYPED), (
        "a method no command calls must be given a command, or a reason in UNTYPED; "
        "and one that is called now must leave UNTYPED"
    )
    assert all(why.strip() for why in UNTYPED.values())


def test_every_command_is_in_the_reference() -> None:
    reference = (ROOT / "docs" / "reference" / "cli.md").read_text("utf-8")

    for name in cli.summaries():
        assert f"| `{name}` |" in reference, name
    for name, command in tree.commands().items():
        assert f"## hmz {name}\n" in reference, name
        for line, _ in _leaves((name,), command):
            if command.commands:
                assert f"### hmz {line}\n" in reference, line
