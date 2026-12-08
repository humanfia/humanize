"""`hmz.tui.pick`: which CLI serves a role, which agent a role opens on, and when one is set."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.coganchor.backends
from hmz.coganchor.backends import Model
from hmz.model.agents import Runs
from hmz.model.flows import AgentRole
from hmz.tui import pick

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable


def _role(name: str, harness: str = "", clis: Iterable[str] = ()) -> AgentRole:
    """An agent role as the daemon says it: the harness it names, the CLIs that fill it."""
    return AgentRole(name, harness=harness, clis=tuple(clis))


@contextmanager
def _daemon(answer: object) -> Generator[mock.MagicMock]:
    peer = mock.MagicMock()
    peer.call.return_value = answer
    with (
        mock.patch("hmz.reach.local.start"),
        mock.patch("hmz.where.at"),
        mock.patch("hmz.reach.link.dialed", return_value=(peer, None)),
    ):
        yield peer


def _heard(ready: Iterable[str], adding: dict[str, str] | None = None) -> None:
    """Has `flows.backends` answered: claude, codex and mine, `ready` those that open."""
    opens = set(ready)
    answer: dict[str, Any] = {
        "clis": {
            cli: {"accounts": [], "ready": cli in opens}
            for cli in ("claude", "codex", "mine")
        },
        "installable": {cli: [] for cli in adding or {}},
        # Every CLI hmz drives says what adds it, installed or not.
        "adding": {"claude": "install claude", **(adding or {})},
        "envs": ["local"],
    }
    with _daemon(answer):
        pick.agents_here()


@pytest.fixture(autouse=True)
def ready(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every backend opens without further setup here, until a test says not."""

    def written(effort: str) -> str:
        return effort or "auto"

    monkeypatch.setattr(hmz.coganchor.backends, "written", written)
    _heard({"claude", "codex", "mine"})


@pytest.mark.parametrize(
    ("backend", "role", "answer"),
    [
        ("claude", None, True),
        ("anything", None, True),
        ("claude", _role("r", clis=("claude", "mine")), True),
        ("mine", _role("r", clis=("claude", "mine")), True),
        ("codex", _role("r", "claude", ("claude",)), False),
        ("codex", _role("r", clis=("codex",)), True),
        ("mine", _role("r", clis=("codex",)), False),
    ],
)
def test_serves_is_what_the_daemon_said_fills_the_role(
    backend: str, role: AgentRole | None, answer: bool
) -> None:
    assert pick.serves(backend, role) is answer


def test_a_cli_still_to_install_serves_a_role_that_names_no_other_harness() -> None:
    _heard({"claude"}, {"kimi": "install kimi"})

    assert pick.serves("kimi", _role("r", clis=("claude",)))
    assert pick.serves("kimi", _role("r", "kimi"))
    assert not pick.serves("kimi", _role("r", "claude", ("claude",)))
    assert not pick.serves("nowhere", _role("r"))
    assert pick.adding("kimi") == "install kimi"
    assert pick.adding("claude") == "install claude"
    assert pick.adding("nowhere") == ""
    # An installed CLI the daemon did not name for the role does not fill it.
    assert not pick.serves("codex", _role("r", clis=("claude",)))


@pytest.mark.parametrize(
    ("efforts", "spec"),
    [
        (("max", "high", "low"), "claude/opus:high"),
        (("max", "medium", "low"), "claude/opus:low"),
        ((), "claude/opus:auto"),
    ],
)
def test_opens_on_the_first_model_at_high_or_its_least(
    efforts: tuple[str, ...], spec: str
) -> None:
    agents = {"claude": (Model("opus", efforts), Model("sonnet", ("high",)))}

    assert pick.opens_on(agents) == [Runs(spec)]


def test_opens_on_skips_a_backend_that_said_nothing_or_will_not_open() -> None:
    _heard({"claude", "mine"})
    agents = {
        "claude": (),
        "codex": (Model("gpt", ("high",)),),
        "mine": (Model("m", ("high",)),),
    }

    assert pick.opens_on(agents) == [Runs("mine/m:high")]


def test_opens_on_skips_a_backend_that_cannot_fill_the_role() -> None:
    agents = {"mine": (Model("m", ()),), "codex": (Model("gpt", ("high",)),)}

    assert pick.opens_on(agents, _role("r", clis=("claude", "codex"))) == [
        Runs("codex/gpt:high")
    ]


def test_opens_on_nothing_where_nothing_will_do() -> None:
    _heard(())

    assert pick.opens_on({"claude": (Model("opus", ("high",)),)}) == []
    assert pick.opens_on({}) == []


def test_opens_on_nothing_the_daemon_has_not_said_opens() -> None:
    assert pick.opens_on({"other": (Model("x", ("high",)),)}) == []


def test_settled_keeps_what_was_remembered_in_the_flows_order() -> None:
    roles = [_role("b"), _role("a")]
    runs = {
        "a": Runs("codex/gpt:low"),
        "b": Runs("claude/opus:max", "work"),
        "old": Runs("x/y"),
    }

    held = pick.settled(runs, roles)

    assert list(held.items()) == [("b", runs["b"]), ("a", runs["a"])]


def test_settled_leaves_a_new_role_unanswered_with_nothing_to_fall_back_on() -> None:
    assert pick.settled({}, [_role("a")]) == {}


def test_settled_falls_back_for_a_new_role_on_an_agent_that_serves_it() -> None:
    agents = {"mine": (Model("m", ("high",)),), "claude": (Model("opus", ("high",)),)}
    roles = [_role("kept"), _role("new", "claude", ("claude",))]

    held = pick.settled({"kept": Runs("codex/gpt:low")}, roles, agents)

    assert held == {"kept": Runs("codex/gpt:low"), "new": Runs("claude/opus:high")}


def test_settled_leaves_a_role_unanswered_where_no_agent_serves_it() -> None:
    agents = {"codex": (Model("gpt", ("high",)),)}

    assert pick.settled({}, [_role("r", "claude", ("claude",))], agents) == {}


@pytest.mark.parametrize(
    ("spec", "answer"),
    [
        ("claude/opus:high", True),
        ("claude/opus", True),
        ("opencode/provider/model:low", True),
        ("claude/", False),
        ("claude/:high", False),
        ("", False),
        ("/opus:high", False),
    ],
)
def test_complete_needs_a_cli_and_a_model(spec: str, answer: bool) -> None:
    assert pick.complete(Runs(spec)) is answer
