"""What a CLI has only in a home that files are written into, over the wire.

A flow's tools, or its settings. Its owner gives no file to a home on the machine of the work, and
so runs it here in a mirror of that.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

import pytest

from tests.support.doubles_agents import MCP, Standins, standins

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_programs import TOOLS, Programs, runs, starting
from ..support.harness_talk import Talk, agent, opening, placement
from .test_agents_agy import AGY
from .test_agents_cursor import CURSOR
from .test_harness_host_family import BOX, FAMILY

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: By harness: its package, its stand-in, its model, and a turn with what is answered where the
#: flow's tools reach it.
OFFERED = {
    "agy": ("agy", AGY, "gemini-3.8-pro-high", "call secret", "{}"),
    "cursor-agent": (
        "cursor_agent",
        MCP + CURSOR,
        "composer-2.5",
        "servers",
        "humanize",
    ),
}

TOOL = {"name": "secret", "about": "Says it.", "takes": {"type": "object"}}

REMEDY = "pass no harness_env, or a LocalEnv"

#: Where each is offered them, and what to ask for instead of a machine where it is not.
WHERE = {
    "agy": f"only where this machine starts it; {REMEDY}",
    "cursor-agent": "anywhere but on the machine of the work; "
    "pass no harness_env, or that of another machine",
}


@pytest.fixture(params=OFFERED)
def harness(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def held(harness: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    (tmp_path / "a").mkdir()
    made = standins(tmp_path, monkeypatch)
    made.install(harness, OFFERED[harness][1])
    return made


@pytest.fixture
def owner(held: Standins, harness: str, tmp_path: Path) -> Iterator[Owner]:
    del held
    with starting(Owner(BUILTIN / OFFERED[harness][0]), tmp_path) as one:
        yield one


def _said(
    tmp_path: Path, where: str, kind: str = "auto", **over: Any
) -> dict[str, Any]:
    """Where a session works, on another machine, and where its owner runs its CLI."""
    given: dict[str, Any] = {"given": None} if where == "there" else {}
    serves = [sys.executable, "-c", TOOLS, "secret"]
    at: dict[str, Any] = {"driver": "ssh", "provider": "box", "anchor": BOX}
    cwd = "/w" if where == "there" else str(tmp_path / "a")
    return {
        "placement": placement("/w", **at, harness={"kind": kind}),
        "runs": runs(tmp_path, where=where, cwd=cwd, tools=serves, **given),
        **over,
    }


def _asks(harness: str) -> dict[str, Any]:
    return agent(harness=harness, model=OFFERED[harness][2], effort="")


def test_tools_that_it_is_not_offered_there_have_it_run_here_in_a_mirror(
    owner: Owner, harness: str, tmp_path: Path
) -> None:
    """Of the kind that has the owner open the session again with the CLI here."""
    said: dict[str, Any] = {"agent": _asks(harness), "tools": [TOOL]}
    there = _said(tmp_path, "there", **said)
    refused = owner.refused("session.open", **opening("/w", **there))
    assert refused.kind == "UnsupportedOperation"
    assert refused.message.startswith(
        f"{harness} is offered the flow's mcp-mode tools "
    )

    talk = Talk(owner, tmp_path, **_said(tmp_path, "here", **said))
    _, _, _, prompt, answer = OFFERED[harness]
    assert talk.turn(prompt=prompt)["text"] == answer


def test_a_harness_asked_to_run_there_is_refused_the_tools_with_what_to_ask_instead(
    owner: Owner, held: Standins, harness: str, tmp_path: Path
) -> None:
    said = _said(tmp_path, "there", "env", agent=_asks(harness), tools=[TOOL])
    refused = owner.refused("session.open", **opening("/w", **said))
    assert refused.kind == "UnsupportedOperation"
    assert refused.message == (
        f"ssh@[box]: {harness}'s harness cannot run where harness_env (env) says: {harness} is "
        f"offered the flow's mcp-mode tools {WHERE[harness]}"
    )
    assert not held.calls()


def test_on_a_third_machine_only_a_harness_with_a_home_there_is_offered_tools(
    owner: Owner, harness: str, tmp_path: Path
) -> None:
    said = _said(tmp_path, "apart", "env", agent=_asks(harness), tools=[TOOL])
    _, _, _, prompt, answer = OFFERED[harness]
    if harness == "cursor-agent":
        assert Talk(owner, tmp_path, **said).turn(prompt=prompt)["text"] == answer
        return
    refused = owner.refused("session.open", **opening("/w", **said))
    assert refused.kind == "UnsupportedOperation"
    assert refused.message.endswith(f"mcp-mode tools {WHERE[harness]}")


def test_without_tools_it_runs_there(
    owner: Owner, harness: str, tmp_path: Path
) -> None:
    there = _said(tmp_path, "there", agent=_asks(harness))
    # No such directory is here for the stand-in to be started in.
    there["runs"]["cwd"] = str(tmp_path / "a")
    assert Talk(owner, tmp_path, **there).turn(prompt="hello")["text"] == "hello"


def test_a_move_refused_for_its_tools_leaves_the_session_where_it_was(
    owner: Owner, harness: str, tmp_path: Path
) -> None:
    said: dict[str, Any] = {"agent": _asks(harness), "tools": [TOOL]}
    programs: Programs = owner.adds.__self__  # pyright: ignore[reportFunctionMemberAccess]
    talk = Talk(owner, tmp_path, **_said(tmp_path, "here", **said))
    was = programs.opened["s1"]
    there = _said(tmp_path, "there")
    there["placement"]["workdir"] = "/other"
    refused = owner.refused("session.move", session_id="s1", **there)
    assert refused.kind == "UnsupportedOperation"
    programs.opened["s1"] = was

    _, _, _, prompt, answer = OFFERED[harness]
    assert talk.turn(prompt=prompt)["text"] == answer
    assert owner.of("process.start")[-1]["session_id"] == "s1"


def test_qwen_with_its_memory_is_refused_there_for_the_settings_of_its_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every process of it is started in a home with a `settings.json` of the session's."""
    (tmp_path / "a").mkdir()
    standins(tmp_path, monkeypatch).install("qwen", FAMILY["qwen"][0])
    asks = agent(harness="qwen", model=FAMILY["qwen"][1], effort="", memory=True)
    with starting(Owner(BUILTIN / "qwen"), tmp_path) as owner:
        for kind, before in (
            ("auto", ""),
            ("env", "ssh@[box]: qwen's harness cannot "),
        ):
            there = _said(tmp_path, "there", kind, agent=asks)
            refused = owner.refused("session.open", **opening("/w", **there))
            assert refused.kind == "UnsupportedOperation"
            assert refused.message.startswith(before or "qwen is driven only where ")
            assert refused.message.endswith(
                f"only where this machine starts it; {REMEDY}"
            )
        talk = Talk(owner, tmp_path, **_said(tmp_path, "here", agent=asks))
        assert talk.turn(prompt="one")["text"] == "one"
