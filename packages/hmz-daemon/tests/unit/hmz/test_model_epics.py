"""`hmz.model.epics`: what an epic is, and how a list of them is found."""

from __future__ import annotations

from pathlib import Path

from hmz.daemon._internal.model.epics import (
    BUNDLE,
    CHAT,
    ENDINGS,
    FLOW,
    RUNNING,
    UNFINISHED,
    Drove,
    Ran,
    found,
)


def test_every_way_an_epic_goes_is_listed_going_first_and_killed_last() -> None:
    assert ENDINGS == (RUNNING, "done", "failed", "stopped", UNFINISHED)


def test_a_run_is_found_by_how_it_went_its_flow_and_its_task() -> None:
    ran = Ran(Path("20260101T000000.000Z-ab"), flow="ralph", task="Fix it")

    assert found(ran, "done")
    assert found(ran, "done", how="done", flow="ralph", text="fix")
    assert found(ran, "done", text="RALPH")
    assert found(ran, "done", text="000z-ab")
    assert not found(ran, "done", how="failed")
    assert not found(ran, "done", flow="chat")
    assert not found(ran, "done", text="break")


def test_a_chat_is_found_as_a_chat_whatever_flow_it_names() -> None:
    chat = Ran(Path("c"), flow="ralph", kind=CHAT)

    assert chat.chat
    assert found(chat, "done", flow="chat")
    assert not found(chat, "done", flow="ralph")
    assert not Ran(Path("e")).chat
    assert Ran(Path("e")).kind == FLOW


def test_an_epic_is_called_after_its_directory() -> None:
    assert Ran(Path("/x/20260101T000000.000Z-ab")).name == "20260101T000000.000Z-ab"


def test_an_agent_is_spelled_as_a_flag_spells_it() -> None:
    assert Drove("builder", "claude", "opus", "high", "work").spec == (
        "claude@work/opus:high"
    )
    assert Drove("builder", "codex", "gpt-5", "").spec == "codex/gpt-5:auto"


def test_a_bundle_is_called_after_the_epic_it_holds() -> None:
    assert BUNDLE.format(epic="x") == "x.hmzepic"
