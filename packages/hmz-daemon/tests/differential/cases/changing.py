"""Several accounts of one provider, removed, put right and signed into while agents run as them."""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any

from . import case
from .accounts import LOGIN
from .chat import listens
from .routes import (
    NAMED,
    as_accounts,
    balanced,
    flowed,
    follows,
    goes,
    limited,
    program,
    taken,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Session, Side

FIRST, SECOND, THIRD = (f"claude@{one}/m" for one in ("first", "second", "third"))

#: The stand-in is let in by what it is signed in with, which it looks for as each turn begins.
SIGNED = """    global key
    held = pathlib.Path(os.environ["CLAUDE_SECURESTORAGE_CONFIG_DIR"], ".credentials.json")
    key = held.read_text().strip() if held.exists() else "none-refused"
"""


#: Longer than what a CLI reads of its sign-in is answered as it was read before.
FRESH = 1.2


def answers(key: str) -> dict[str, dict[str, str]]:
    return {"answers": {"ANTHROPIC_API_KEY": key}}


def makes(name: str, key: str) -> Callable[[Session], object]:
    who = {"cli": "claude", "name": name, "way": "key"}
    return lambda client: client.call("accounts.create", **who, **answers(key))


def does(what: str, name: str, **said: Any) -> Callable[[Session], object]:
    return lambda client: client.call(
        f"accounts.{what}", cli="claude", name=name, **said
    )


def along(*names: str) -> str:
    return f"[nous.v]\ngraph = {json.dumps(names)}\n"


def chatted(on: Side, first: list[Callable[[Session], object]], *turns: object) -> None:
    """A chat at the nous, with what is done before it and between its turns."""
    client = on.start()
    for one in first:
        one(client)
    where = str(on.project)
    slot = client.call("chat.start", workspace=where, agent="v", task="one")["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    follows(client, listens)
    for turn in turns:
        if callable(turn):
            turn(client)
            continue
        client.call("chat.say", workspace=where, slot=slot, text=turn)
        follows(client, listens)
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    follows(client, lambda one: one["type"] == "ended")
    taken(on)


@case(drives=True, differs=NAMED)
def removed(on: Side) -> None:
    """An agent goes on as the accounts it took turns as; another is refused for want of one."""
    as_accounts()
    on.program("claude", program())
    on.settings(along(FIRST, SECOND, THIRD))
    has = [makes("first", "sk-refused"), makes("second", "sk"), makes("third", "sk-3")]
    gone = does("remove", "second"), does("remove", "first")
    chat = {"workspace": str(on.project), "agent": "v", "task": "five"}
    chatted(
        on, has, "two", gone[0], "three", gone[1], "four",
        lambda client: client.call("chat.start", **chat),
    )  # fmt: skip


@case(drives=True, differs=NAMED)
def put_right(on: Side) -> None:
    """A key corrected is the next agent's, and one removed and made again too."""
    as_accounts()
    on.settings(along(FIRST, SECOND) + limited(FIRST))
    client, sub = flowed(on)
    makes("first", "sk-throttled")(client)
    makes("second", "sk")(client)
    two = [("a", "one"), ("b", "two")]
    goes(client, sub, "v", two)
    does("correct", "first", **answers("sk-1"))(client)
    goes(client, sub, "v", two)
    does("correct", "first", **answers("sk-refused"))(client)
    does("remove", "second")(client)
    makes("second", "sk-2")(client)
    goes(client, sub, "v", two)
    taken(on)


@case(drives=True, differs=NAMED)
def balanced_among(on: Side) -> None:
    """One that is limited is left for last a while, by whatever the others are picked."""
    as_accounts()
    ways = ("round-robin", "least-busy")
    among = {FIRST: 1, SECOND: 1, THIRD: 1}
    on.settings(
        limited(*among) + "".join(balanced(f"v-{how}", how, among) for how in ways)
    )
    client, sub = flowed(on)
    for name, key in (("first", "sk-throttled"), ("second", "sk-spent")):
        makes(name, key)(client)
    makes("third", "sk")(client)
    for how in ways:
        goes(client, sub, f"v-{how}", [("a", "one"), ("b", "two"), ("a", "three")])
    taken(on)


@case(drives=True, differs=NAMED | LOGIN)
def signed_into_again(on: Side) -> None:
    """A sign-in of the CLI's own that expires in a turn, is had again, and is taken away."""
    as_accounts()
    begins = '    way = (key or model).rpartition("-")[2]\n'
    assert begins in program()
    on.program("claude", program().replace(begins, SIGNED + begins))
    on.settings(along(FIRST, SECOND, THIRD))

    def signs(name: str, held: str) -> Callable[[Session], object]:
        def signs_in(client: Session) -> None:
            does("login", name, way="login", answers={})(client)
            at = on.data / "hmz/providers/claude" / name / "home/.credentials.json"
            at.write_text(held)

        return signs_in

    def later(_: Session) -> None:
        time.sleep(FRESH)

    chatted(
        on,
        [signs("first", "x-1"), signs("second", "x-2"), signs("third", "x-3")],
        signs("first", "x-refused"),
        later,
        "two",
        signs("first", "x-1"),
        later,
        "three",
        signs("first", "x-refused"),
        does("remove", "second"),
        later,
        "four",
    )
