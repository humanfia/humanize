"""What a session has wherever its harness runs, and what is left where it ran before.

No machine is reached and no CLI is started.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers._internal.model.budget import Counting
from hmz.drivers.harnessdriving.placing import Placement

from ...support.harness_owner import BUILTIN
from ...support.harness_talk import agent, homed, steps
from .harness_here import (
    APART,
    GPU,
    MIRRORED,
    THERE,
    At,
    Host,
    refusal,
    runs,
    scripted,
    serving,
)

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


@pytest.mark.parametrize(
    ("driver", "provider", "afar"),
    [("local", "", False), ("local", "elsewhere", True), ("ssh", "box", True)],
)
def test_a_machine_that_has_a_name_is_another_than_this_one(
    driver: str, provider: str, afar: bool
) -> None:
    """Also where the package that reaches it is called as the env driver of this one is."""
    assert Placement(driver, provider, PurePosixPath("/work")).afar is afar


# --------------------------------------------------------------- what it is opened with


@pytest.mark.parametrize(
    ("harness", "at"),
    [
        ("claude", THERE),
        ("claude", APART),
        ("claude", MIRRORED),
        # Which hands its CLI the tools over its own pipes.
        ("omp", THERE),
        # A model called from here, wherever its work is.
        ("litellm", At()),
    ],
)
def test_a_flow_s_tools_and_skills_are_offered_wherever_its_harness_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    at: At,
) -> None:
    homed(tmp_path, monkeypatch, "claude", "omp")
    skill = {"name": "review", "at": str(tmp_path / "review")}
    with serving(BUILTIN / harness, harness) as host:
        session = host.opens(
            at,
            # Whose memory is kept: one kept out is kept out here alone, by some of them.
            agent=agent(harness=harness, model="openai/m", effort="", memory=True),
            tools=[NOTE],
            skills=[skill],
        )
        assert runs(session)[0] == at.where
        assert [one.name for one in session.conversation.tools] == ["note"]
        (loaded,) = session.engine.loaded
        assert (loaded.name, str(loaded.at)) == (skill["name"], skill["at"])


def test_a_harness_on_an_environment_leaves_the_directory_it_was_named_by(
    host: Host, tmp_path: Path
) -> None:
    """It has that environment's variables, and writes nothing in it."""
    kept = tmp_path / "other"
    kept.mkdir()
    (kept / "keep.txt").write_text("untouched")
    said = {"SCRIPTED_TOKEN": "42", "SCRIPTED_GONE": None}
    on = {**GPU["on"], "workdir": str(kept)}

    session = host.opens(APART.asks(on=on, env_vars=said))
    host.turn(session)

    assert session.engine.environment()["SCRIPTED_TOKEN"] == "42"
    assert "SCRIPTED_GONE" in session.engine.hushed()
    assert [one.name for one in kept.iterdir()] == ["keep.txt"]
    assert (kept / "keep.txt").read_text() == "untouched"


# ------------------------------------------------------------------------- where it runs


@pytest.mark.parametrize("asked", ["env", "auto"])
def test_a_harness_keeps_its_own_memory_as_it_was_asked_to_only_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asked: str
) -> None:
    """What it is asked of is on this machine, wherever its work is."""
    homed(tmp_path, monkeypatch, "claude")
    said = agent(
        harness="claude",
        model="m",
        effort="",
        memory=True,
        memory_dir=str(tmp_path / "memory"),
    )
    with serving(BUILTIN / "claude", "claude") as host:
        assert host.opens(MIRRORED, agent=said)
        why = refusal(
            lambda: host.opens(THERE.asks(kind=asked), agent=said),
            "UnsupportedOperation",
        )
    # Left to its owner, it is opened again where it can be.
    assert why.startswith("ssh@[box]: ") is (asked == "env")
    assert "memory" in why


@pytest.mark.parametrize("hung", ["ask_user", "pre_tool_use"])
def test_a_harness_that_starts_no_program_stays_as_it_was_for_a_hook_hung_later(
    package: Path, host: Host, hung: str
) -> None:
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    manifest.write_text(said.replace("= true", "= false").replace('"cli", ', ""))
    session = host.opens(At())
    engine = session.engine

    host.turn(session, "alpha", hooks=(hung,))
    host.turn(session, "beta")

    assert session.engine is engine
    assert host.turn(session, "recall")["text"] == "alpha\nbeta"


# ------------------------------------------------------------------ what it leaves behind


def test_the_cli_a_session_moved_away_from_is_stopped_as_it_closes(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Until then its conversation may still be forked from."""
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    session = host.opens(workdir=str(first))
    host.turn(session)
    was = session.engine
    stopped: list[Any] = []

    def stop(engine: Any) -> None:
        stopped.append(engine)

    monkeypatch.setattr(type(was), "stop", stop)

    assert not host.moves(session, workdir=str(first))
    assert session.engine is was
    assert host.moves(session, workdir=str(second))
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
    """From its start, and whatever its CLI reports after."""
    spend = steps(["spend", "small", {"output": 3}])
    for model, counting in (("counted-one", "exact"), ("one", "unknown")):
        host.peer.told.clear()
        session = host.opens(workdir=str(tmp_path), agent=agent(model=model))
        host.turn(session, spend)
        told = [said for one, said in host.peer.told if one == "turn.usage"]
        assert {one["counting"] for one in told} == {counting}, model
        assert told[-1]["models"] == {"small": {"kinds": {"output": 3}}}
        # Said before any of it was spent, for a limit that must not be passed unseen.
        assert bool(told[0]["models"]) is (counting == "exact")


def test_a_report_says_no_better_than_its_harness_can(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that accounts for its tokens calls none of them exact."""
    session = host.opens(workdir=str(tmp_path))
    accounts = property(lambda _: Counting.ACCOUNTED)
    monkeypatch.setattr(type(session.engine), "counting", accounts)
    host.turn(session, steps(["spend", "small", {"output": 3}]))
    told = [said for one, said in host.peer.told if one == "turn.usage"]
    assert {one["counting"] for one in told} == {"accounted"}


def test_a_turn_started_onward_is_told_to_its_engine_as_going_on(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Which keeps the deadline of what the turn before still waits for."""
    session = host.opens(workdir=str(tmp_path))
    took = session.conversation.attempt
    heard: list[bool] = []

    def attempt(prompt: str, *, onward: bool, **over: Any) -> Any:
        heard.append(onward)
        return took(prompt, onward=onward, **over)

    monkeypatch.setattr(session.conversation, "attempt", attempt)
    for onward in (False, True, True, False):
        host.turn(session, onward=onward)
    assert heard == [False, True, True, False]
