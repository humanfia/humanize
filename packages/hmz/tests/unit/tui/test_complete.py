"""`hmz.tui.complete`: what the editor offers to finish a command, a flow or a path with."""

# The catalogue is read off the loop: a test waits on what it keeps.
# ruff: noqa: SLF001

from __future__ import annotations

import contextlib
import os
import time
import types
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.sdk.frontend import NativeCommand
from hmz.tui import complete
from hmz.tui.complete import VIEWS, Command, hinted, offered, paths, tagged

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


def _does(app: object, words: list[str]) -> None:
    """What running a command does, which nothing here runs."""


COMMANDS = (
    Command("flow", "choose a flow", _does),
    Command("flows", "the flows page", _does),
    Command(
        "settings", "every setting", _does, offers=("accounts", "general", "runtimes")
    ),
    Command("stop", "stop the flow", _does),
)


#: The hosts and repositories the catalogue's flows are in.
AT = "git.test/team"


def _daemon(listed: Callable[[], list[str]]) -> Any:
    """This machine's daemon, answering `catalog.list` with the ids `listed` names."""
    peer = mock.MagicMock()

    def call(method: str, params: dict[str, Any], **_: object) -> dict[str, Any]:
        assert method == "catalog.list"
        assert not params
        return {
            "flows": [
                {"id": one, "description": "", "versions": []} for one in listed()
            ]
        }

    peer.call.side_effect = call
    return mock.patch("hmz.sdk.Client.local", return_value=contextlib.nullcontext(peer))


def _offered_soon(typed: str) -> list[str]:
    """What is offered once the catalogue read off the loop has landed."""
    deadline = time.monotonic() + 10
    while not (said := offered(typed, COMMANDS)) and time.monotonic() < deadline:
        time.sleep(0.01)
    return said


@pytest.fixture(autouse=True)
def flows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[list[str]]:
    """The flows the catalogue lists, as this machine's daemon would list them, read already."""
    names = [f"{AT}/chat", f"{AT}/rlar", f"{AT}/rlar2", f"{AT}/review"]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(complete, "_HELD", [])
    with _daemon(lambda: names):
        complete._read(int(time.monotonic() / complete._FOR))
        yield names


def test_a_command_is_offered_in_every_view_by_default() -> None:
    one = Command("x", "about", _does)

    assert one.where == VIEWS == {"monitor", "home", "session", "outworlder"}
    assert (one.takes, one.offers, one.refuses, one.unlisted, one.now) == (
        "",
        (),
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("/", ["/flow", "/flows", "/settings", "/stop"]),
        ("/s", ["/settings", "/stop"]),
        ("/fl", ["/flow", "/flows"]),
        ("/x", []),
        # Written out in full: nothing, so enter sends the line.
        ("/flow", []),
        ("/stop", []),
    ],
)
def test_a_slash_offers_the_commands_it_could_become(
    typed: str, expected: list[str]
) -> None:
    assert offered(typed, COMMANDS) == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("/settings ", ["accounts", "general", "runtimes"]),
        ("/settings g", ["general"]),
        ("/settings general", []),
        ("/settings general more", []),
        ("/stop ", []),
        ("/nothing ", []),
    ],
)
def test_after_a_command_its_own_words_are_offered(
    typed: str, expected: list[str]
) -> None:
    assert offered(typed, COMMANDS) == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("/flow ", [f"{AT}/chat", f"{AT}/review", f"{AT}/rlar", f"{AT}/rlar2"]),
        (f"/flow {AT}/r", [f"{AT}/review", f"{AT}/rlar", f"{AT}/rlar2"]),
        (f"/flow {AT}/rlar", []),
        (f"/flow {AT}/rlar2 more", []),
    ],
)
def test_flow_offers_the_flows(typed: str, expected: list[str]) -> None:
    assert sorted(offered(typed, COMMANDS)) == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("$", [f"${AT}/chat", f"${AT}/review", f"${AT}/rlar", f"${AT}/rlar2"]),
        (f"${AT}/rl", [f"${AT}/rlar", f"${AT}/rlar2"]),
        (f"${AT}/rlar", []),
        (f"${AT}/rlar fix the bug", []),
    ],
)
def test_a_dollar_offers_the_flows_under_the_sigil(
    typed: str, expected: list[str]
) -> None:
    assert sorted(offered(typed, COMMANDS)) == expected


@pytest.mark.parametrize("typed", ["$", "$r", "/flow ", "/flow r"])
def test_no_flow_is_offered_while_one_cannot_be_chosen(typed: str) -> None:
    assert offered(typed, COMMANDS, flows=False) == []


@pytest.mark.parametrize("typed", ["", "fix the bug", " /flow", "a $flow"])
def test_prose_is_offered_nothing(typed: str) -> None:
    assert offered(typed, COMMANDS) == []


def test_the_catalogue_is_read_once_for_a_while_of_typing_and_off_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads: list[None] = []

    def listed() -> list[str]:
        reads.append(None)
        return [f"{AT}/once"]

    # One moment of the clock, so that every keystroke here falls inside it.
    monkeypatch.setattr(complete, "time", types.SimpleNamespace(monotonic=lambda: 7.0))
    monkeypatch.setattr(complete, "_HELD", [])

    with _daemon(listed):
        assert _offered_soon("$") == [f"${AT}/once"]
        for typed in ("$g", f"${AT}/o", f"${AT}/on"):
            assert offered(typed, COMMANDS) == [f"${AT}/once"]

    assert len(reads) == 1


def test_a_daemon_not_reached_is_asked_again_a_moment_later_off_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [7000.0]
    monkeypatch.setattr(
        complete, "time", types.SimpleNamespace(monotonic=lambda: now[0])
    )
    monkeypatch.setattr(complete, "_HELD", [])
    with mock.patch("hmz.sdk.Client.local", side_effect=OSError("not up")) as dial:
        assert offered("$", COMMANDS) == []
        deadline = time.monotonic() + 10
        while (
            dial.call_count < 1 or complete._READING.locked()
        ) and time.monotonic() < deadline:
            time.sleep(0.01)
        # Not at every keystroke of the same moment.
        assert offered("$g", COMMANDS) == []
        time.sleep(0.05)
        assert dial.call_count == 1

    now[0] += complete._FOR
    # The moment has passed: asked again off the loop, the last answer standing meanwhile.
    assert _offered_soon(f"${AT}/r") == [f"${AT}/rlar", f"${AT}/rlar2", f"${AT}/review"]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("/stop", "stop"),
        ("/settings general", "settings"),
        ("/sto", ""),
        ("stop", ""),
        ("/", ""),
        ("$chat", ""),
    ],
)
def test_hinted_names_the_command_being_written(typed: str, expected: str) -> None:
    assert hinted(typed, COMMANDS) == expected


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "tree"
    (root / "src").mkdir(parents=True)
    (root / "specs").mkdir()
    (root / "setup.py").write_text("")
    (root / ".hidden").write_text("")
    (root / "README.md").write_text("")
    monkeypatch.chdir(root)
    return root


def test_a_path_is_finished_as_a_shell_would(tree: Path) -> None:
    assert paths("s") == ["setup.py", f"specs{os.sep}", f"src{os.sep}"]


def test_a_dot_file_is_offered_only_once_a_dot_is_typed(tree: Path) -> None:
    assert ".hidden" not in paths("")
    assert paths(".") == [".hidden"]


def test_a_path_keeps_the_directory_it_was_typed_under(tree: Path) -> None:
    (tree / "src" / "main.py").write_text("")

    assert paths(f"src{os.sep}m") == [f"src{os.sep}main.py"]


def test_an_absolute_path_is_finished_from_the_root(tree: Path) -> None:
    assert paths(f"{tree}{os.sep}R") == [f"{tree}{os.sep}README.md"]


def test_a_home_is_kept_as_a_tilde(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tree))

    assert paths("~") == [f"~{os.sep}"]
    assert paths(f"~{os.sep}R") == [f"~{os.sep}README.md"]


@pytest.mark.parametrize(
    "typed", ["~somebody", f"no-such-dir{os.sep}x", f"setup.py{os.sep}"]
)
def test_what_cannot_be_read_is_offered_nothing(tree: Path, typed: str) -> None:
    assert paths(typed) == []


#: A chat's catalogue, as its harness's driver exposes it.
NATIVES = (
    NativeCommand("/", "compact", "Compact the conversation", "pass"),
    NativeCommand("/", "config", "Open the settings", "refuse"),
    NativeCommand("/", "stop", "A harness's own stop", "pass"),
    NativeCommand("$", "review", "Review the change", "call"),
    NativeCommand("$", "rlar", "A skill of the flow's name", "call"),
    NativeCommand("!", "", "Run a shell command", "emulate"),
    NativeCommand("@", "", "Mention a file", "pass"),
)


def test_in_a_chat_the_harness_commands_follow_humanizes_own() -> None:
    assert offered("/", COMMANDS, natives=NATIVES) == [
        "/flow",
        "/flows",
        "/settings",
        "/stop",
        "/compact",
    ]


def test_in_a_chat_a_command_only_the_harness_serves_is_not_offered() -> None:
    assert offered("/con", COMMANDS, natives=NATIVES) == []


def test_in_a_chat_the_skills_come_ahead_of_the_flows_a_name_that_is_both_once() -> (
    None
):
    assert offered("$", COMMANDS, natives=NATIVES) == [
        "$review",
        "$rlar",
        f"${AT}/chat",
        f"${AT}/rlar",
        f"${AT}/rlar2",
        f"${AT}/review",
    ]


def test_in_a_chat_the_skills_are_offered_while_no_flow_can_be_chosen() -> None:
    assert offered("$r", COMMANDS, flows=False, natives=NATIVES) == [
        "$review",
        "$rlar",
    ]


def test_in_a_chat_an_at_offers_files(tree: Path) -> None:
    assert offered("@s", COMMANDS, natives=NATIVES) == [
        "@setup.py",
        f"@specs{os.sep}",
        f"@src{os.sep}",
    ]


def test_outside_a_chat_an_at_is_prose(tree: Path) -> None:
    assert offered("@s", COMMANDS) == []


@pytest.mark.parametrize(
    ("offer", "prefer", "said"),
    [
        ("$review", "native", "skill · Review the change"),
        ("$chat", "native", "flow"),
        (
            "$rlar",
            "native",
            "skill and flow: runs the skill; /flow rlar starts the flow",
        ),
        (
            "$rlar",
            "flow",
            "skill and flow: runs the flow; /flow rlar starts the flow",
        ),
        ("/compact", "native", "Compact the conversation"),
        ("@src/", "native", "Mention a file"),
        ("$nothing", "native", ""),
    ],
)
def test_a_chats_offer_says_whose_it_is(offer: str, prefer: str, said: str) -> None:
    assert tagged(offer, NATIVES, ["chat", "rlar", "rlar2"], prefer) == said
