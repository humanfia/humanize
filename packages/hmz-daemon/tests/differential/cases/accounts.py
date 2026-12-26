"""`accounts.*`: the accounts of the built-in harness drivers."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from . import case
from .chat import standin

if TYPE_CHECKING:
    from sides import Side

HOST = "the Python host of the built-in drivers"
KEY = "sk-of-nobody"
OWN = {
    r"/calls/\d+/result/argv/0": "the command is run by the Python of its own daemon"
}


def later() -> None:
    """Waits until an account made now is stamped after the last."""
    time.sleep(1.1)


@case(drives=True, due=HOST)
def none(on: Side) -> None:
    on.start().call("accounts.list")


@case(drives=True, due=HOST)
def kept(on: Side) -> None:
    client = on.start()
    mine = {"cli": "claude", "name": "mine"}
    answers = {"ANTHROPIC_API_KEY": KEY}
    client.call("accounts.create", **mine, way="key", answers=answers)
    client.call("accounts.create", **mine, way="key", answers=answers)
    later()
    client.call(
        "accounts.create", cli="codex", name="own", way="env", answers={"A": "b"}
    )
    later()
    client.call(
        "accounts.correct", **mine, answers={"ANTHROPIC_BASE_URL": "http://[::1]:9"}
    )
    client.call("accounts.models", **mine)
    later()
    client.call("accounts.copy", **mine, into="opencode")
    client.call("accounts.remove", cli="codex", name="own")
    client.call("accounts.remove", cli="codex", name="own")
    client.call("accounts.list")


@case(drives=True, due=HOST, differs=OWN)
def refused(on: Side) -> None:
    client = on.start()
    for said in (
        {"cli": "nobody", "name": "a", "way": "env", "answers": {}},
        {"cli": "claude", "name": "a", "way": "no-way", "answers": {}},
        {"cli": "claude", "name": "a", "way": "key", "answers": {}},
        {"cli": "claude", "name": "../a", "way": "env", "answers": {"A": "b"}},
        {"cli": "claude", "name": "_local", "way": "env", "answers": {"A": "b"}},
        {"cli": "claude", "name": "a", "way": "env", "answers": {"A": 1}},
        {"cli": "claude", "name": "a", "way": "login", "answers": {}},
    ):
        client.call("accounts.create", **said)
        client.call("accounts.login", **said)
        names = [str(name) for name in said["answers"]]
        client.call("accounts.preview", cli=said["cli"], way=said["way"], names=names)
    client.call("accounts.correct", cli="claude", name="a", answers={})
    client.call("accounts.copy", cli="claude", name="a", into="codex")
    client.call("accounts.models", cli="claude", name="a")
    client.call("accounts.models", cli="nobody", name="a")


@case(drives=True, due=HOST, differs=OWN)
def signed_into(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    mine = {"cli": "claude", "name": "mine", "way": "login"}
    client.call("accounts.preview", cli="claude", way="login", names=[])
    client.call("accounts.login", **mine, answers={})
