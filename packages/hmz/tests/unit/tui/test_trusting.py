"""A session refused as `FolderUntrusted`: the question whether to trust the folder, asked once.

protocol/flow: `FolderUntrusted`; protocol/daemon/openrpc.json: `folders.trust`, and an epic's
Ending, whose `error` names the class and whose `why` ends with the command that trusts it.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, cast
from unittest import mock

import pytest
from textual.app import App
from textual.widgets import Label

from hmz.tui import humanfia
from hmz.tui.app import Humanize
from hmz.tui.interface import state
from hmz.tui.model.flows import Declaration
from hmz.tui.trusting import Trusting, Trusts, Untrusted, untrusted

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import ComposeResult
    from textual.pilot import Pilot

HERE = (
    "The project settings of /w/app are not trusted as they are now: "
    ".claude/settings.json (hooks.*.*.hooks.*). Trust them with `hmz env trust /w/app`."
)
THERE = (
    "The project settings of /srv/app are not trusted as they are now: "
    ".codex/config.toml (mcp_servers). "
    "Trust them with `hmz env trust --env ssh@box /srv/app`."
)


@pytest.mark.parametrize(
    ("said", "found"),
    [
        (HERE, Untrusted(None, "/w/app")),
        (f"FolderUntrusted: {HERE}", Untrusted(None, "/w/app")),
        (THERE, Untrusted("ssh@box", "/srv/app")),
        ("HarnessSandboxed: no fence here", None),
        ("Trust them with `hmz env trust`.", None),
        (f"{HERE} And then something else.", None),
        # Each word as a POSIX shell takes it back.
        ("Trust them with `hmz env trust '/w/my app'`.", Untrusted(None, "/w/my app")),
        ("Trust them with `hmz env trust '/w/it'\\''s'`.", Untrusted(None, "/w/it's")),
        ("Trust them with `hmz env trust '/w/a`b'`.", Untrusted(None, "/w/a`b")),
        (
            "Trust them with `hmz env trust --env 'ssh@my box' $'/w/a\\x1b\\u0085\\\\\\''`.",
            Untrusted("ssh@my box", "/w/a\x1b\x85\\'"),
        ),
        ("Trust them with `hmz env trust /w/a;rm`.", None),
        ("Trust them with `hmz env trust $(id)`.", None),
        ("Trust them with `hmz env trust '/w/a`.", None),
        ("Trust them with `hmz env trust /w/a /w/b`.", None),
    ],
)
def test_the_folder_is_read_off_the_command_the_message_ends_with(
    said: str, found: Untrusted | None
) -> None:
    assert untrusted(said) == found


class _Stands(App[None]):
    """An interface with a line on it, which a question is put over."""

    def get_css_variables(self) -> dict[str, str]:
        return {**humanfia.FALLBACK, **super().get_css_variables()}

    def compose(self) -> ComposeResult:
        yield Label("a transcript")


class _Daemon:
    """What the daemon was asked, answering each `folders.trust` as told."""

    def __init__(self, *refuses: Exception) -> None:
        self.asked: list[tuple[str, str, dict[str, Any], bool]] = []
        self.refuses = list(refuses)

    def __call__(
        self, daemon: str, method: str, params: dict[str, Any], *, writes: bool = False
    ) -> dict[str, Any]:
        self.asked.append((daemon, method, dict(params), writes))
        if self.refuses:
            raise self.refuses.pop(0)
        return {
            "env": params.get("env", ""),
            "root": params["path"],
            "digest": "0" * 64,
            "found": [],
        }


async def _until(pilot: Pilot[None], ready: Callable[[], bool]) -> None:
    for _ in range(300):
        if ready():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"never came: {pilot.app.screen_stack}")


async def _asked(pilot: Pilot[None]) -> Trusts:
    await _until(pilot, lambda: isinstance(pilot.app.screen, Trusts))
    # Drawn whole before it is answered, as somebody would see it.
    await pilot.pause()
    shown = pilot.app.screen
    assert isinstance(shown, Trusts)
    return shown


async def test_yes_trusts_the_folder_the_message_names_and_says_so() -> None:
    async with _Stands().run_test() as pilot:
        daemon, told = _Daemon(), mock.Mock()
        trusting = Trusting(pilot.app, told, calls=daemon)

        trusting.asks("local", f"FolderUntrusted: {HERE}")
        question = await _asked(pilot)

        # The daemon's message says which files, and is what is asked about.
        assert HERE in str(question.about)
        assert [one[:2] for one in question.rows()] == [
            ("no", "Not now"),
            ("yes", "Trust this folder"),
        ]
        question.dismiss("yes")
        await _until(pilot, lambda: bool(told.call_args_list))

        assert daemon.asked == [("local", "folders.trust", {"path": "/w/app"}, True)]
        (said, *_), _ = told.call_args
        assert "/w/app" in said
        assert "again" in said


async def test_a_folder_of_another_machine_is_trusted_there() -> None:
    async with _Stands().run_test() as pilot:
        daemon, told = _Daemon(), mock.Mock()
        trusting = Trusting(pilot.app, told, calls=daemon)

        trusting.asks("box", THERE)
        (await _asked(pilot)).dismiss("yes")
        await _until(pilot, lambda: bool(daemon.asked))

        assert daemon.asked == [
            ("box", "folders.trust", {"path": "/srv/app", "env": "ssh@box"}, True)
        ]


@pytest.mark.parametrize("answer", ["no", None], ids=["not now", "esc"])
async def test_a_folder_answered_no_is_not_asked_about_again(
    answer: str | None,
) -> None:
    async with _Stands().run_test() as pilot:
        daemon, told = _Daemon(), mock.Mock()
        trusting = Trusting(pilot.app, told, calls=daemon)

        trusting.asks("local", HERE)
        (await _asked(pilot)).dismiss(answer)
        await _until(pilot, lambda: not isinstance(pilot.app.screen, Trusts))

        trusting.asks("local", HERE)
        await pilot.pause()
        assert not isinstance(pilot.app.screen, Trusts)
        assert daemon.asked == []

        # Another folder, or the same one of another daemon, is asked about.
        trusting.asks("box", HERE)
        (await _asked(pilot)).dismiss("no")
        await _until(pilot, lambda: not isinstance(pilot.app.screen, Trusts))
        trusting.asks("local", THERE)
        await _asked(pilot)


async def test_the_focus_starts_on_not_trusting_it() -> None:
    async with _Stands().run_test() as pilot:
        daemon = _Daemon()
        trusting = Trusting(pilot.app, mock.Mock(), calls=daemon)

        trusting.asks("local", HERE)
        await _asked(pilot)
        await pilot.press("enter")
        await _until(pilot, lambda: not isinstance(pilot.app.screen, Trusts))

        assert daemon.asked == []
        trusting.asks("local", HERE)
        await pilot.pause()
        assert not isinstance(pilot.app.screen, Trusts)


async def test_a_character_of_control_is_shown_by_its_code() -> None:
    said = (
        "The project settings of /w/a\x1b[2J are not trusted as they are now: "
        ".mcp.json\x9b\u202e. Trust them with `hmz env trust $'/w/a\\x1b[2J'`."
    )
    async with _Stands().run_test() as pilot:
        daemon, told = _Daemon(), mock.Mock()
        trusting = Trusting(pilot.app, told, calls=daemon)

        trusting.asks("local", said)
        question = await _asked(pilot)
        about = str(question.about)
        assert "\x1b" not in about
        assert "\x9b" not in about
        assert "\u202e" not in about
        assert ".mcp.json\\x9b\\u202e" in about
        assert "/w/a\\x1b[2J" in about
        question.dismiss("yes")
        await _until(pilot, lambda: bool(told.call_args_list))

        assert daemon.asked == [
            ("local", "folders.trust", {"path": "/w/a\x1b[2J"}, True)
        ]
        (shown, *_), _ = told.call_args
        assert "\x1b" not in shown
        assert "/w/a\\x1b[2J" in shown


async def test_a_folder_being_asked_about_is_not_asked_about_twice() -> None:
    async with _Stands().run_test() as pilot:
        trusting = Trusting(pilot.app, mock.Mock(), calls=_Daemon())

        trusting.asks("local", HERE)
        await _asked(pilot)
        trusting.asks("local", f"FolderUntrusted: {HERE}")
        await pilot.pause()

        assert sum(isinstance(one, Trusts) for one in pilot.app.screen_stack) == 1


async def test_a_message_naming_no_folder_asks_nothing() -> None:
    async with _Stands().run_test() as pilot:
        trusting = Trusting(pilot.app, mock.Mock(), calls=_Daemon())

        trusting.asks("local", "HarnessSandboxed: no fence here")
        await pilot.pause()

        assert not isinstance(pilot.app.screen, Trusts)


async def test_a_refusal_of_the_trust_is_said() -> None:
    async with _Stands().run_test() as pilot:
        told = mock.Mock()
        trusting = Trusting(
            pilot.app, told, calls=_Daemon(OSError("There is no folder /w/app."))
        )

        trusting.asks("local", HERE)
        (await _asked(pilot)).dismiss("yes")
        await _until(pilot, lambda: bool(told.call_args_list))

        told.assert_called_once_with("hmz: There is no folder /w/app.", "red")


def _nothing(*_args: object, **_kw: object) -> None:
    return None


def _none_kept(*_args: object, **_kw: object) -> dict[str, object]:
    return {}


def _asks(humanize: Humanize) -> mock.Mock:
    """What the stand-in for its asking was asked."""
    return cast("mock.Mock", humanize._trusting.asks)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


@pytest.fixture
def humanize(monkeypatch: pytest.MonkeyPatch) -> Humanize:
    """The interface before it is mounted, everything it reads as it opens stood in for."""
    monkeypatch.setattr(state, "declared_of", _nothing)
    monkeypatch.setattr(state, "kept_here", _none_kept)
    monkeypatch.setattr(state, "declaration", Declaration)
    monkeypatch.setattr(state, "params_of", _nothing)
    monkeypatch.delenv("TEXTUAL_THEME", raising=False)
    made = Humanize()
    monkeypatch.setattr(made, "show", mock.Mock())
    monkeypatch.setattr(made, "_trusting", mock.Mock())
    return made


def test_an_epic_ended_as_folder_untrusted_asks_about_its_folder(
    humanize: Humanize,
) -> None:
    why = f"FolderUntrusted: {HERE}"

    humanize._ended(  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        {
            "run": 99,
            "how": "failed",
            "why": why,
            "error": "FolderUntrusted",
            "fields": {},
        }
    )

    _asks(humanize).assert_called_once_with("local", why)


def test_an_epic_ended_otherwise_asks_nothing(humanize: Humanize) -> None:
    humanize._ended(  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        {
            "run": 99,
            "how": "failed",
            "why": "HarnessSandboxed: no fence here",
            "error": "HarnessSandboxed",
            "fields": {},
        }
    )

    _asks(humanize).assert_not_called()


def test_a_chat_turn_refused_so_asks_about_its_folder(
    humanize: Humanize, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A turn that could not be taken says the daemon's message, which names the command."""
    monkeypatch.setattr(humanize, "_heard", mock.Mock())

    humanize._takes({"type": "event", "kind": "failed", "text": THERE})  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    humanize._takes({"type": "event", "kind": "failed", "text": "the CLI died"})  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    _asks(humanize).assert_called_once_with("local", THERE)
