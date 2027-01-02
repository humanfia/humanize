"""`accounts.*`: the accounts of the built-in harness drivers."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from . import case, puts
from .chat import standin

if TYPE_CHECKING:
    from sides import Side

KEY = "sk-of-nobody"
#: What is said where the CLI asked is on no `PATH`.
_MISSING = (
    "the daemon starts it, and says itself that it is not there",
    r"claude would not say what it runs: claude is not installed on this machine\.",
)

#: What signs a CLI in under the swaps of its account, where `accounts.login` names it.
_PLAIN = "what runs a program as it is, held to swaps, is a mode of coganchor's own now"
LOGIN = {
    r"/calls/\d+/result/argv/1": (_PLAIN, puts(("^cog$", "internal"))),
    r"/calls/\d+/result/argv/2": (_PLAIN, puts(("^--plain$", "plain"))),
}


def later() -> None:
    """Waits until an account made now is stamped after the last."""
    time.sleep(1.1)


@case(drives=True)
def none(on: Side) -> None:
    on.start().call("accounts.list")


@case(drives=True, differs={"/calls/5/error/message": _MISSING})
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


@case(drives=True, differs={"/calls/24/error/message": _MISSING} | LOGIN)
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


@case(drives=True, differs=LOGIN)
def signed_into(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    mine = {"cli": "claude", "name": "mine", "way": "login"}
    client.call("accounts.preview", cli="claude", way="login", names=[])
    client.call("accounts.login", **mine, answers={})


@case(drives=True)
def corrected(on: Side) -> None:
    client = on.start()
    mine = {"cli": "claude", "name": "mine"}
    # What `env` asks is whatever it was made with, `key` one name of its own.
    made = {"ANTHROPIC_API_KEY": KEY, "ANTHROPIC_BASE_URL": "http://localhost:9"}
    client.call("accounts.create", **mine, way="env", answers=made)
    client.call("accounts.create", **{**mine, "name": "key"}, way="key", answers={
        "ANTHROPIC_API_KEY": KEY
    })  # fmt: skip
    for answers in (
        {}, {"ANTHROPIC_BASE_URL": "http://localhost:10"}, {"ANTHROPIC_BASE_URL": ""},
        {"MORE": "x"}, {"A B": "x"}, {"MORE": 3},
    ):  # fmt: skip
        client.call("accounts.correct", **mine, answers=answers)
    client.call("accounts.correct", **mine)
    client.call("accounts.correct", cli="claude", name="key", answers={
        "ANTHROPIC_API_KEY": f"{KEY}-else"
    })  # fmt: skip
    client.call("accounts.list")


@case(drives=True)
def asked(on: Side) -> None:
    """What each CLI runs, as each account of it: a stand-in answers, and one that will not."""
    on.program("claude", standin())
    on.program("codex", "raise SystemExit('codex: not today')\n")
    client = on.start()
    mine = {"cli": "claude", "name": "mine"}
    client.call(
        "accounts.create", **mine, way="key", answers={"ANTHROPIC_API_KEY": KEY}
    )
    client.call("accounts.models", **mine)
    client.call("accounts.models", cli="claude", name="")
    client.call("accounts.models", cli="codex", name="")
    client.call("accounts.list")
    (on.bin / "models-refused").touch()
    client.call("accounts.models", **mine)
    client.call("accounts.list")
    client.call("nous.scan")
    (on.bin / "models-refused").unlink()
    client.call("nous.scan")
    client.call("nous.list")
    client.call("accounts.list")
