"""What a session has wherever its harness runs, and what is left where it ran before.

No machine is reached and no CLI is started: whatever a machine would be asked is answered by a
turn of the controller's stood in for.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import controller, crossing
from hmz.drivers._internal.model.budget import Counting
from tests.support.harness_here import (
    AFAR,
    AUTO,
    ENV,
    GPU,
    HERE,
    IN_MIRROR,
    NATIVE,
    SHADOW,
    Asking,
    Host,
    moves,
    runs,
    scripted,
    serving,
)
from tests.support.harness_owner import BUILTIN
from tests.support.harness_talk import agent, homed, steps

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

NOTE: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return scripted(tmp_path, monkeypatch)


@pytest.fixture
def host(package: Path) -> Iterator[Host]:
    with serving(package) as one:
        yield one


@pytest.fixture
def asking(monkeypatch: pytest.MonkeyPatch) -> Asking:
    """Every machine has the CLI and can fence, and no project there starts anything."""

    def nothing(*_: Any) -> list[str]:
        return []

    ask = Asking()
    monkeypatch.setattr(controller.shared(), "start_turn", ask)
    monkeypatch.setattr(crossing, "found", nothing)
    return ask


# --------------------------------------------------------------- what it is opened with


@pytest.mark.parametrize(
    ("harness", "asked", "at"),
    [
        ("claude", ENV, NATIVE),
        ("claude", GPU, AFAR),
        ("claude", HERE, IN_MIRROR),
        # Which hands its CLI the tools over its own pipes.
        ("omp", ENV, NATIVE),
        # A model called from here, wherever its work is.
        ("litellm", AUTO, None),
    ],
)
def test_a_flow_s_tools_and_skills_are_offered_wherever_its_harness_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    asking: Asking,
    harness: str,
    asked: dict[str, Any],
    at: tuple[str, bool, str, str | None] | None,
) -> None:
    """REQ-HRNDRV-008."""
    del asking
    homed(tmp_path, monkeypatch, "claude", "omp")
    skill = {"name": "review", "at": str(tmp_path / "review")}
    with serving(BUILTIN / harness, harness) as host:
        session = host.opens(
            SHADOW,
            asked,
            # Whose memory is kept: one kept out is kept out here alone, by some of them.
            agent=agent(harness=harness, model="openai/m", effort="", memory=True),
            tools=[NOTE],
            skills=[skill],
        )
        assert runs(session) == at
        assert [one.name for one in session.conversation.tools] == ["note"]
        (loaded,) = session.engine.loaded
        assert (loaded.name, str(loaded.at)) == (skill["name"], skill["at"])


def test_a_harness_on_an_environment_leaves_the_directory_it_was_named_by(
    host: Host, tmp_path: Path
) -> None:
    """REQ-HRNDRV-008: it has that environment's variables, and writes nothing in it."""
    kept = tmp_path / "other"
    kept.mkdir()
    (kept / "keep.txt").write_text("untouched")
    said = {"SCRIPTED_TOKEN": "42", "SCRIPTED_GONE": None}
    on = {**GPU["on"], "workdir": str(kept)}

    session = host.opens(SHADOW, {**GPU, "on": on, "env_vars": said})
    host.turn(session)

    assert runs(session) == AFAR
    assert session.engine.environment()["SCRIPTED_TOKEN"] == "42"
    assert "SCRIPTED_GONE" in session.engine.hushed()
    assert [one.name for one in kept.iterdir()] == ["keep.txt"]
    assert (kept / "keep.txt").read_text() == "untouched"


# ------------------------------------------------------------------------- where it runs


@pytest.mark.parametrize(("machine", "at"), [("one", NATIVE), ("another", AFAR)])
def test_a_machine_reached_by_another_route_is_the_machine_of_the_work(
    host: Host, asking: Asking, machine: str, at: tuple[str, bool, str, str | None]
) -> None:
    """REQ-HRNDRV-008: by its id and who the work is done as, whatever the way there."""
    del asking
    on = {**GPU["on"], "machine_id": machine, "uid": 1000}

    session = host.opens(
        SHADOW, {**GPU, "on": on}, where={"machine_id": "one", "uid": 1000}
    )

    assert runs(session) == at


@pytest.mark.parametrize("hung", ["ask_user", "pre_tool_use"])
def test_a_harness_that_starts_no_program_stays_as_it_was_for_a_hook_hung_later(
    package: Path, host: Host, asking: Asking, hung: str
) -> None:
    """REQ-HRNDRV-008."""
    del asking
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    manifest.write_text(said.replace("= true", "= false").replace('"cli", ', ""))
    session = host.opens(SHADOW)
    engine = session.engine
    assert runs(session) is None

    host.turn(session, "alpha", hooks=(hung,))
    host.turn(session, "beta")

    assert runs(session) is None
    assert session.engine is engine
    assert host.turn(session, "recall")["text"] == "alpha\nbeta"


@pytest.mark.parametrize(("scoped", "at"), [(True, IN_MIRROR), (False, NATIVE)])
def test_a_harness_whose_memory_the_run_keeps_stays_where_the_run_is(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    asking: Asking,
    scoped: bool,
    at: tuple[str, bool, str, str | None],
) -> None:
    """REQ-HRNDRV-008: the directory of it is on this machine."""
    del asking
    homed(tmp_path, monkeypatch, "claude")
    memory = str(tmp_path / "memory") if scoped else None
    said = agent(harness="claude", model="m", effort="", memory=True, memory_dir=memory)
    with serving(BUILTIN / "claude", "claude") as host:
        assert runs(host.opens(SHADOW, agent=said)) == at


# ------------------------------------------------------------------ what it leaves behind


def test_the_cli_a_session_moved_away_from_is_stopped_as_it_closes(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-025: until then its conversation may still be forked from."""
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    session = host.opens(None, workdir=str(first))
    host.turn(session)
    was = session.engine
    stopped: list[Any] = []

    def stop(engine: Any) -> None:
        stopped.append(engine)

    monkeypatch.setattr(type(was), "stop", stop)

    assert not moves(session, None, workdir=str(first))
    assert session.engine is was
    assert moves(session, None, workdir=str(second))
    now = session.engine
    assert now is not was
    host.turn(session)
    assert stopped == []

    session.closes()

    assert sorted(map(id, stopped)) == sorted((id(now), id(was)))


# ------------------------------------------------------------------------ what it spends


def test_a_turn_of_a_harness_that_cannot_say_what_it_spends_is_known_of_nothing(
    host: Host, tmp_path: Path
) -> None:
    """REQ-HRNDRV-029: from its start, and whatever its CLI reports after."""
    spend = steps(["spend", "small", {"output": 3}])
    for model, counting in (("counted-one", "exact"), ("one", "unknown")):
        host.peer.told.clear()
        session = host.opens(None, workdir=str(tmp_path), agent=agent(model=model))
        host.turn(session, spend)
        told = [said for one, said in host.peer.told if one == "turn.usage"]
        assert {one["counting"] for one in told} == {counting}, model
        assert told[-1]["models"] == {"small": {"kinds": {"output": 3}}}
        # Said before any of it was spent, for a limit that must not be passed unseen.
        assert bool(told[0]["models"]) is (counting == "exact")


def test_a_report_says_no_better_than_its_harness_can(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-029: one that accounts for its tokens calls none of them exact."""
    session = host.opens(None, workdir=str(tmp_path))
    accounts = property(lambda _: Counting.ACCOUNTED)
    monkeypatch.setattr(type(session.engine), "counting", accounts)
    host.turn(session, steps(["spend", "small", {"output": 3}]))
    told = [said for one, said in host.peer.told if one == "turn.usage"]
    assert {one["counting"] for one in told} == {"accounted"}


def test_a_turn_started_onward_is_told_to_its_engine_as_going_on(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008: which keeps the deadline of what the turn before still waits for."""
    session = host.opens(None, workdir=str(tmp_path))
    took = session.conversation.attempt
    heard: list[bool] = []

    def attempt(prompt: str, *, onward: bool, **over: Any) -> Any:
        heard.append(onward)
        return took(prompt, onward=onward, **over)

    monkeypatch.setattr(session.conversation, "attempt", attempt)
    for onward in (False, True, True, False):
        host.turn(session, onward=onward)
    assert heard == [False, True, True, False]
