"""`hmz.model.chat`: what one line typed in a chat is."""

from __future__ import annotations

from hmz.daemon._internal.model.agents import NativeCommand
from hmz.daemon._internal.model.chat import RESERVED, resolve

CATALOG = [
    NativeCommand("/", "compact", "compacts", "call"),
    NativeCommand("/", "login", "signs in", "refuse"),
    NativeCommand("$", "review", "reviews", "pass"),
    NativeCommand("!", "", "no shell here", "refuse"),
]


def test_words_are_prose() -> None:
    assert resolve("fix it", catalog=CATALOG, flows=(), prefer="native").kind == "prose"
    assert resolve("", catalog=CATALOG, flows=(), prefer="native").kind == "prose"


def test_a_reserved_name_is_hmzs_whatever_the_harness_lists() -> None:
    assert "clear" in RESERVED
    read = resolve("/resume abc", catalog=CATALOG, flows=(), prefer="native")
    assert (read.kind, read.name, read.rest) == ("reserved", "resume", "abc")


def test_a_dollar_name_that_is_both_goes_where_the_chat_prefers() -> None:
    native = resolve(
        "$review the diff", catalog=CATALOG, flows={"review"}, prefer="native"
    )
    flow = resolve("$review the diff", catalog=CATALOG, flows={"review"}, prefer="flow")
    assert (native.kind, native.entry) == ("native", CATALOG[2])
    assert (flow.kind, flow.name, flow.rest) == ("flow", "review", "the diff")


def test_what_the_harness_serves_only_itself_is_refused() -> None:
    login = resolve("/login", catalog=CATALOG, flows=(), prefer="native")
    shell = resolve("!ls", catalog=CATALOG, flows=(), prefer="native")
    assert login.kind == "refused"
    assert (shell.kind, shell.why) == ("refused", "no shell here")


def test_a_slash_name_is_said_until_the_harness_has_listed_its_catalogue() -> None:
    # pi lists `/compact` before it has been asked for its own commands.
    early = [NativeCommand("/", "compact", "compacts", "call")]

    before = resolve(
        "/fix-tests now", catalog=early, flows=(), prefer="native", listed=False
    )
    after = resolve("/fix-tests now", catalog=early, flows=(), prefer="native")

    assert before.kind == "prose"
    assert (after.kind, after.why) == ("refused", "no such command: /fix-tests")
    # What it does list is served either way.
    listed = resolve("/compact", catalog=early, flows=(), prefer="native", listed=False)
    assert (listed.kind, listed.entry) == ("native", early[0])
