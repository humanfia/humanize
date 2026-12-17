"""`hmz.tui.pick`: what is installed here and what a workspace remembers, asked of the daemon."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock

from hmz.model.accounts import Model
from hmz.tui.pick.calls import agents_here, kept_here

if TYPE_CHECKING:
    from collections.abc import Generator

#: What `flows.backends` answers: claude installed, signed in here and as one account, and
#: kimi waiting on its extra.
_BACKENDS: dict[str, Any] = {
    "clis": {
        "claude": {
            "accounts": [
                {
                    "name": "",
                    "models": [{"name": "opus", "efforts": ["high", "low"]}],
                    "asked": True,
                },
                {
                    "name": "work",
                    "models": [{"name": "sonnet", "efforts": ["high"]}],
                    "asked": True,
                },
            ]
        },
        "codex": {"accounts": [{"name": "", "models": [], "asked": False}]},
    },
    "installable": {"kimi": [{"name": "k2", "efforts": []}]},
    "envs": ["local"],
}


def _named(cli: str) -> mock.MagicMock:
    """A profile of each CLI, kimi alone running a turn as a fleet."""
    return mock.MagicMock(swarms=cli == "kimi")


@contextmanager
def _daemon(answer: object) -> Generator[mock.MagicMock]:
    peer = mock.MagicMock()
    peer.call.return_value = answer
    with (
        mock.patch("hmz.reach.local.start"),
        mock.patch("hmz.where.at"),
        mock.patch("hmz.reach.link.dialed", return_value=(peer, None)),
        mock.patch("hmz.coganchor.backends.named", _named),
    ):
        yield peer


def test_what_is_installed_is_what_the_daemon_answers_for_this_machine_s_sign_in() -> (
    None
):
    with _daemon(_BACKENDS) as peer:
        installed, installable = agents_here()

    # Asked in the workspace the interface runs in, which is where a CLI would be opened.
    assert peer.call.call_args.args[:2] == (
        "flows.backends",
        {"workspace": str(Path.cwd())},
    )
    assert list(installed) == ["claude", "codex"]
    opus: Model
    (opus,) = installed["claude"]
    assert (opus.name, opus.efforts) == ("opus", ("high", "low"))
    assert opus.swarms is False
    assert installed["codex"] == ()
    # Whether a model runs as a fleet is its CLI's own, which the daemon does not say.
    assert installable == {"kimi": (Model("k2", (), swarms=True),)}


def test_a_daemon_not_reached_has_nothing_installed() -> None:
    with _daemon(None) as peer:
        peer.call.side_effect = OSError("no daemon")
        assert agents_here() == ({}, {})


def test_what_a_workspace_remembers_is_settings_get() -> None:
    with _daemon({"chat": "claude/opus:high", "prefer": "flow"}) as peer:
        assert kept_here("/work") == {"chat": "claude/opus:high", "prefer": "flow"}

    assert peer.call.call_args.args[:2] == ("settings.get", {"workspace": "/work"})


def test_a_daemon_not_reached_remembers_nothing() -> None:
    with _daemon(None) as peer:
        peer.call.side_effect = OSError("no daemon")
        assert kept_here("/work") == {}
