"""`hmz.tui.pick`: making an account over the daemon, signing it in here, and the terminal."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast
from unittest import mock

import pytest
from textual.app import SuspendNotSupported

from hmz.sdk.frontend import Provider
from hmz.tui.pick import accounts

if TYPE_CHECKING:
    from collections.abc import Generator

    from textual.app import App

#: What `accounts.list` answers: claude, which has a key and its own login, and codex.
_LISTED: dict[str, Any] = {
    "accounts": [
        {"cli": "claude", "name": "work", "way": "key", "sets": ["KEY"], "made": "m"},
        {"cli": "claude", "name": "", "way": "", "sets": []},
    ],
    "backends": [
        {
            "cli": "claude",
            "ways": [
                {
                    "name": "key",
                    "about": "a key",
                    "terminal": False,
                    "asks": [{"env": "KEY", "about": "the key", "secret": True}],
                },
                {"name": "login", "about": "its own", "terminal": True, "asks": []},
            ],
        },
        {"cli": "codex", "ways": []},
    ],
}

#: What `flows.backends` answers: claude installed here, as its own sign-in and as `work`.
_BACKENDS: dict[str, Any] = {
    "clis": {
        "claude": {
            "accounts": [
                {"name": "", "models": [], "asked": ""},
                {
                    "name": "work",
                    "models": [{"name": "opus", "efforts": ["high"]}],
                    "asked": "2026-12-01T00:00:00Z",
                },
            ]
        }
    },
    "installable": {},
    "envs": ["local"],
}


@dataclass
class _Daemon:
    """This machine's daemon: what each method answers, and every call made of it."""

    answers: dict[str, Any] = field(default_factory=dict[str, Any])
    calls: list[tuple[str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, dict[str, Any]]]
    )

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        del idem, seconds
        said = dict(params or {})
        self.calls.append((method, said))
        answer = self.answers.get(method, {})
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return answer(said)
        return answer

    def close(self) -> None:
        return None

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]


@pytest.fixture
def daemon() -> Generator[_Daemon]:
    peer = _Daemon({"accounts.list": _LISTED, "flows.backends": _BACKENDS})
    with mock.patch("hmz.sdk.Client.local", return_value=contextlib.nullcontext(peer)):
        yield peer


@dataclass
class _Host:
    """The interface: answers the form with what it was given, and hands the terminal over."""

    answer: accounts.Signs | None = None
    suspends: bool = True
    held: list[str] = field(default_factory=list[str])
    forms: list[accounts.Signing] = field(default_factory=list[accounts.Signing])

    async def push_screen_wait(self, screen: accounts.Signing) -> accounts.Signs | None:
        self.held.append(type(screen).__name__)
        self.forms.append(screen)
        return self.answer

    @contextlib.contextmanager
    def suspend(self) -> Generator[None]:
        if not self.suspends:
            raise SuspendNotSupported
        self.held.append("suspended")
        yield
        self.held.append("resumed")


def _signs(way: str, also: tuple[str, ...] = ()) -> accounts.Signs:
    return accounts.Signs("home", {"KEY": "k"}, "claude", way, also)


def _kept(name: str, way: str, made: str = "") -> Provider:
    """An account of claude's that sets `KEY`, as the daemon says one."""
    return Provider(
        cli="claude",
        name=name,
        way=way,
        sets=("KEY",),
        made=made,
        models=(),
        asked="",
        serves=(),
        usable=True,
    )


async def _made(host: _Host) -> accounts.Made:
    return await accounts.made(cast("App[None]", host), "claude")


def test_what_a_daemon_keeps_is_read_once_and_read_back_without_values(
    daemon: _Daemon,
) -> None:
    held = accounts.kept("local")

    assert daemon.methods() == ["accounts.list", "flows.backends"]
    assert held.here == frozenset({"claude"})
    assert held.clis() == ["claude", "codex"]
    assert [one.name for one in held.accounts("claude")] == ["work", ""]
    assert held.find("claude", "work") == _kept("work", "key", "m")
    key, login = held.ways("claude")
    assert (key.name, key.terminal, [one.env for one in key.asks]) == (
        "key",
        False,
        ["KEY"],
    )
    assert key.asks[0].secret
    assert (
        login.terminal
    )  # it runs a command of its own, which the daemon says when asked
    assert held.way("claude", "nope") is None


async def test_made_of_a_form_walked_out_of_is_nothing(daemon: _Daemon) -> None:
    host = _Host()

    assert await _made(host) == accounts.Made()
    assert host.held == ["Signing"]
    assert daemon.methods() == ["accounts.list", "flows.backends"]


async def test_made_of_a_daemon_not_reached_says_why(daemon: _Daemon) -> None:
    daemon.answers["accounts.list"] = OSError("no daemon")
    host = _Host()

    assert await _made(host) == accounts.Made(why="no daemon")
    assert host.held == []


async def test_made_refuses_a_way_the_backend_has_not(daemon: _Daemon) -> None:
    made = await _made(_Host(_signs("sso")))

    assert made == accounts.Made(why="sso is not a sign-in method for claude.")
    assert "accounts.create" not in daemon.methods()


async def test_made_says_why_the_daemon_would_not_write_an_account(
    daemon: _Daemon,
) -> None:
    daemon.answers["accounts.create"] = OSError("name taken")

    assert await _made(_Host(_signs("key"))) == accounts.Made(why="name taken")


async def test_made_has_a_way_that_runs_nothing_written_down_and_copied(
    daemon: _Daemon,
) -> None:
    def copies(said: dict[str, Any]) -> dict[str, Any]:
        if said["into"] == "codex":
            raise OSError("codex reads no such key")
        return {}

    daemon.answers["accounts.copy"] = copies
    host = _Host(_signs("key", ("codex", "opencode")))

    made = await _made(host)

    assert made == accounts.Made(provider=_kept("home", "key"), copied=("opencode",))
    assert "suspended" not in host.held
    assert (
        "accounts.create",
        {"cli": "claude", "name": "home", "way": "key", "answers": {"KEY": "k"}},
    ) in daemon.calls


@pytest.mark.parametrize(("status", "copied"), [(0, ("codex",)), (3, ())])
async def test_made_signs_in_here_with_the_terminal_handed_over(
    daemon: _Daemon, status: int, copied: tuple[str, ...]
) -> None:
    daemon.answers["accounts.login"] = {
        "argv": ["claude", "login"],
        "env": {"KEY": "k"},
        "cwd": "/accounts/home",
    }
    host = _Host(_signs("login", ("codex",)))
    started = mock.MagicMock()
    started.wait.return_value = status

    with mock.patch("subprocess.Popen", return_value=started) as popen:
        made = await _made(host)

    assert made == accounts.Made(
        provider=_kept("home", "login"), status=status, way_runs=True, copied=copied
    )
    assert host.held == ["Signing", "suspended", "resumed"]
    assert daemon.calls[2] == (
        "accounts.login",
        {"cli": "claude", "name": "home", "way": "login", "answers": {"KEY": "k"}},
    )
    (argv,), kwargs = popen.call_args
    assert argv == ["claude", "login"]
    assert kwargs["env"]["KEY"] == "k"
    assert kwargs["cwd"] == "/accounts/home"


async def test_made_says_a_way_whose_command_is_missing(daemon: _Daemon) -> None:
    daemon.answers["accounts.login"] = {"argv": ["claude"], "env": {}, "cwd": ""}

    with mock.patch("subprocess.Popen", side_effect=FileNotFoundError("not found")):
        made = await _made(_Host(_signs("login")))

    assert made == accounts.Made(
        provider=_kept("home", "login"),
        status=127,
        why="claude: not found",
        way_runs=True,
    )


async def test_made_says_why_the_daemon_would_not_sign_one_in(
    daemon: _Daemon,
) -> None:
    daemon.answers["accounts.login"] = OSError("login still needs KEY.")

    made = await _made(_Host(_signs("login")))

    assert made == accounts.Made(why="login still needs KEY.")


async def test_a_way_that_needs_a_terminal_is_not_run_for_another_machine(
    daemon: _Daemon,
) -> None:
    held = accounts.kept("local")

    made = await accounts.signed(
        cast("App[None]", _Host()), held, _signs("login"), daemon="box"
    )

    assert made.why == "login runs on this machine, so it is done on Local only"
    assert "accounts.login" not in daemon.methods()


async def test_asks_counts_what_the_account_runs(daemon: _Daemon) -> None:
    daemon.answers["accounts.models"] = {
        "accounts": [{"cli": "claude", "name": "work", "models": ["opus", "sonnet"]}]
    }

    assert await accounts.asks("claude", "work") == (2, "")
    assert daemon.calls == [("accounts.models", {"cli": "claude", "name": "work"})]


@pytest.mark.parametrize(
    ("raised", "why"),
    [
        (OSError("\x1b[31mlogged out\x1b[0m  "), "logged out"),
        (TimeoutError(), "TimeoutError"),
    ],
)
async def test_asks_says_why_an_account_would_not_say(
    daemon: _Daemon, raised: Exception, why: str
) -> None:
    daemon.answers["accounts.models"] = raised

    assert await accounts.asks("claude", "work") == (0, why)


def test_what_each_account_runs_is_read_off_the_daemon(daemon: _Daemon) -> None:
    found = accounts.catalogued()

    assert found["claude", ""] == ((), "")
    ((opus,), asked) = found["claude", "work"]
    assert (opus.name, opus.efforts, asked) == (
        "opus",
        ("high",),
        "2026-12-01T00:00:00Z",
    )


def test_what_each_account_runs_is_nothing_where_the_daemon_is_not_reached(
    daemon: _Daemon,
) -> None:
    daemon.answers["flows.backends"] = OSError("no daemon")

    assert accounts.catalogued() == {}


@pytest.mark.parametrize("suspends", [True, False])
def test_handed_over_runs_what_it_holds_whether_or_not_it_can_suspend(
    suspends: bool,
) -> None:
    host = _Host(suspends=suspends)
    ran: list[bool] = []

    with accounts.handed_over(cast("App[None]", host)):
        ran.append(True)

    assert ran == [True]
    assert host.held == (["suspended", "resumed"] if suspends else [])
