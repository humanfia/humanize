"""How epics are found and ordered in a list of them, and flows by the names they had."""

from __future__ import annotations

from pathlib import Path

import pytest

from hmz.tui._internal.model.epics import CHAT, ENDINGS, Ran, found
from hmz.tui._internal.model.verses import LOCAL, OFFICIAL, USER, renamed, tilded


def test_every_way_an_epic_goes_is_listed_going_first_and_killed_last() -> None:
    assert ENDINGS == ("running", "done", "failed", "stopped", "unfinished")


def test_an_epic_is_found_by_how_it_went_its_flow_and_its_task() -> None:
    ran = Ran(Path("20260101T000000.000Z-ab"), flow="ralph", task="Fix it")

    assert found(ran, "done", how="done", flow="ralph", text="fix")
    assert found(ran, "done", text="000z-ab")
    assert found(ran, "done", text="RALPH")
    assert not found(ran, "done", how="failed")
    assert not found(ran, "done", flow="chat")
    assert not found(ran, "done", text="break")


def test_a_chat_is_found_as_a_chat_whatever_flow_it_names() -> None:
    chat = Ran(Path("c"), flow="ralph", kind=CHAT)

    assert found(chat, "done", flow="chat")
    assert not found(chat, "done", flow="ralph")
    assert not found(chat, "done", text="ralph")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("local/x", "@local/x"),
        ("user/x:sub", "@user/x:sub"),
        ("official/x", "x"),
        ("theirs/x", "@theirs/x"),
        ("nowhere/x", "nowhere/x"),
        ("@local/x", "@local/x"),
        ("x", "x"),
        ("local/a/b", "local/a/b"),
        ("./local/x", "./local/x"),
    ],
)
def test_a_flow_asked_for_by_its_old_name_is_said_by_its_new_one(
    name: str, expected: str
) -> None:
    assert renamed(name, (OFFICIAL, LOCAL, USER, "theirs")) == expected


@pytest.mark.parametrize(
    ("at", "home", "expected"),
    [
        ("/home/me/kept/flows", "/home/me", "~/kept/flows"),
        ("/home/me", "/home/me", "/home/me"),
        ("/srv/flows", "/home/me", "/srv/flows"),
        ("/home/me/flows", "~", "/home/me/flows"),
    ],
)
def test_a_path_under_the_home_directory_is_written_from_a_tilde(
    at: str, home: str, expected: str
) -> None:
    assert tilded(Path(at), Path(home)) == expected
