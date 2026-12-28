"""What one attempt at a turn asks of its engine, and how it says the turn landed."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor.agents import BetweenTurns, Failed
from hmz.coganchor.agents.config import Unserved
from hmz.coganchor.types import Strictness
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.steering import NotOpenError
from hmz.drivers.harnessdriving import params
from hmz.drivers.harnessdriving import turn as turning
from hmz.drivers.harnessdriving.turn import Turn
from hmz.flows.wire import Fault
from tests.support.harness_here import Host, lacking, refusal, scripted, serving
from tests.support.harness_talk import agent, steps

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.drivers.harnessdriving.session import Session


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return scripted(tmp_path, monkeypatch)


@pytest.fixture
def host(package: Path) -> Iterator[Host]:
    with serving(package) as one:
        yield one


@pytest.fixture
def session(host: Host, tmp_path: Path) -> Session:
    return host.opens(None, workdir=str(tmp_path))


def _asked(session: Session, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What the engine is asked of each turn from now on."""
    took = session.conversation.attempt
    asked: list[dict[str, Any]] = []

    def attempt(prompt: str, **over: Any) -> Any:
        asked.append({"prompt": prompt, **over})
        return took(prompt, **over)

    monkeypatch.setattr(session.conversation, "attempt", attempt)
    return asked


# ----------------------------------------------------------------------- what is asked


def test_a_goal_is_refused_by_a_harness_with_no_command_for_one(
    package: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-008."""
    lacking(package, "goal-command")
    with serving(package) as host:
        session = host.opens(None, workdir=str(tmp_path))
        said = refusal(lambda: host.turn(session, goal=True), "UnsupportedOperation")
        assert said == "scripted has no goal command"
        assert host.turn(session)["text"] == "did: go"


def test_a_goal_is_no_command_of_the_cli_s_own(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _asked(session, monkeypatch)
    host.turn(session, "/model big", native=True)
    host.turn(session, "/model big", native=True, goal=True)
    assert [(one["native"], one["goal"]) for one in asked] == [
        (True, False),
        (False, True),
    ]


def test_an_effort_of_a_turn_is_its_own_the_harness_s_or_the_agent_s(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008: null is the agent's, and "" what the CLI runs at by itself."""
    asked = _asked(session, monkeypatch)
    # What it lands with is the conversation's own, which no turn changes by asking.
    landed = [host.turn(session, effort=one)["effort"] for one in ("high", "", None)]
    assert [one["effort"] for one in asked] == ["high", "auto", None]
    assert landed == ["low"] * 3


@pytest.mark.parametrize(
    ("strictness", "asked", "holds"),
    [("exact", True, True), ("exact", False, False), ("off", True, False)],
)
def test_a_turn_is_held_to_its_cap_only_where_it_is_strict_and_asked_for(
    host: Host, tmp_path: Path, strictness: str, asked: bool, holds: bool
) -> None:
    """REQ-HRNDRV-013."""
    session = host.opens(
        None, workdir=str(tmp_path), agent=agent(strictness=strictness)
    )
    host.turn(session, strictly_capped=asked)
    assert session.conversation.strictly_capped is holds


@pytest.mark.parametrize("why", ["", "its account says nothing"])
def test_a_turn_that_cannot_be_counted_says_why_where_its_engine_knows(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """REQ-HRNDRV-013."""
    kind = type(session.engine)

    def holds(self: Strictness, counting: object) -> bool:
        del self, counting
        return False

    monkeypatch.setattr(Strictness, "holds", holds)
    monkeypatch.setattr(kind, "uncounted", property(lambda _: why))
    said = refusal(
        lambda: host.turn(session, strictly_capped=True), "HarnessUnrecoverable"
    )
    assert said.endswith(f"a strict cost cap takes{f': {why}' if why else ''}")
    assert host.turn(session)["text"] == "did: go"


def test_a_shape_asked_for_is_given_under_its_title_and_each_time_whole(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008."""
    asked = _asked(session, monkeypatch)
    shape = {"type": "object", "properties": {"a": {"type": "string"}}}
    for title in ({"title": "Is it done?"}, {}):
        host.turn(session, output_schema={**shape, **title})
    named, plain = (one["schema"] for one in asked)
    assert (named.__name__, plain.__name__) == ("Is_it_done_", "Answer")
    # Who is given one may close it, as some engines do.
    plain.model_json_schema()["properties"].clear()
    assert plain.model_json_schema()["properties"] == {"a": {"type": "string"}}


def test_a_shape_asked_for_again_is_the_same_one(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008: which a CLI started for it is held open for."""
    asked = _asked(session, monkeypatch)
    shape = {"type": "object", "properties": {"a": {"type": "string"}}}
    for one in (shape, dict(shape), {**shape, "title": "Other"}, None, dict(shape)):
        host.turn(session, output_schema=one)
    first, again, other, none, last = [one["schema"] for one in asked]
    assert first is again is last
    assert other is not first
    assert none is None


# ------------------------------------------------------------------------ how it landed


def test_a_turn_lands_with_what_it_said_and_which_model_said_it(
    host: Host, session: Session
) -> None:
    """REQ-HRNDRV-008."""
    landed = host.turn(session, steps(["end", "  all of it \n"]))
    assert (landed["text"], "cut" in landed) == ("  all of it \n", False)
    assert landed["model"] == session.engine.config.model
    host.turn(session, "/model other", native=True)
    assert host.turn(session)["model"] == "other"


def test_a_turn_its_cli_cut_short_says_so(host: Host, session: Session) -> None:
    """REQ-HRNDRV-008."""
    landed = host.turn(session, steps(["end", "half", "max-tokens"]))
    assert (landed["text"], landed["cut"]) == ("half", "max-tokens")


@pytest.mark.parametrize(
    ("raises", "kind"),
    [
        (Unserved("scripted runs no such effort"), "HarnessMissing"),
        (Failed(1, ["scripted"], output="", stderr="broke"), "HarnessUnrecoverable"),
    ],
)
def test_a_setting_the_harness_has_none_of_is_missing_rather_than_a_failure(
    host: Host,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    raises: Exception,
    kind: str,
) -> None:
    def attempt(prompt: str, **over: Any) -> Any:
        del prompt, over
        raise raises

    monkeypatch.setattr(session.conversation, "attempt", attempt)
    assert refusal(lambda: host.turn(session), kind)


# ----------------------------------------------------------------- cutting and steering


class _Going:
    """A turn going on beside the test, until the test ends it."""

    def __init__(self, session: Session, prompt: str) -> None:
        self.turn = Turn(session, "going", Cancelled())
        self.failed: Exception | None = None
        self._asked = params.TurnStart.model_validate(
            {
                "session_id": session.id,
                "turn_id": "going",
                "prompt": prompt,
                "hooks": [],
            }
        )
        self._thread = threading.Thread(target=self._takes, daemon=True)
        self._thread.start()

    def _takes(self) -> None:
        try:
            self.turn.taken(self._asked)
        except Exception as why:  # noqa: BLE001 -- looked at by the test
            self.failed = why

    def ends(self) -> None:
        self._thread.join(30)
        assert not self._thread.is_alive()


def _until(host: Host, text: str) -> None:
    said = threading.Event()
    for _ in range(3000):
        if any(one.get("text") == text for _, one in tuple(host.peer.told)):
            return
        said.wait(0.01)
    raise AssertionError(f"{text!r} was never said")


def test_a_cli_that_goes_on_after_it_was_cut_off_is_cut_off_again(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-014."""
    cut = session.conversation.cut
    cuts: list[int] = []

    def deaf(**over: Any) -> Any:
        cuts.append(1)
        if len(cuts) == 1:
            raise OSError("not begun")
        return cut(**over) if len(cuts) > 2 else None

    monkeypatch.setattr(turning, "_AGAIN", 0.01)
    monkeypatch.setattr(session.conversation, "cut", deaf)
    going = _Going(session, steps(["say", "begun"], ["wait"]))
    _until(host, "begun")
    going.turn.interrupts()
    going.ends()
    assert len(cuts) >= 3


def test_a_turn_given_up_for_its_session_has_let_go_of_it(
    host: Host, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-014."""
    attempt = session.conversation.attempt
    let_go = threading.Event()

    def slowly(*asked: Any, **over: Any) -> Iterator[Any]:
        try:
            yield from attempt(*asked, **over)
        finally:
            threading.Event().wait(0.3)
            let_go.set()

    monkeypatch.setattr(session.conversation, "attempt", slowly)
    going = _Going(session, steps(["say", "begun"], ["wait"]))
    _until(host, "begun")
    going.turn.halts()
    assert let_go.is_set()
    going.ends()


@pytest.mark.parametrize(
    ("raises", "kind", "refused"),
    [
        (NotImplementedError("it has no way in"), "UnsupportedOperation", None),
        (BetweenTurns("no turn is open"), "SessionError", "between-turns"),
        (NotOpenError("no turn is open yet"), "SessionError", "between-turns"),
        (OSError("the pipe is gone"), "SessionError", "refused"),
        (KeyError(), "SessionError", "refused"),
    ],
)
def test_a_word_that_is_not_taken_says_why(
    host: Host,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    raises: Exception,
    kind: str,
    refused: str | None,
) -> None:
    """REQ-HRNDRV-015."""

    def interject(text: str) -> None:
        del text
        raise raises

    monkeypatch.setattr(session.conversation, "interject", interject)
    going = _Going(session, steps(["say", "begun"], ["wait"]))
    _until(host, "begun")
    with pytest.raises(Fault) as why:
        going.turn.steered("more")
    assert (why.value.kind, why.value.data.get("refusal")) == (kind, refused)
    assert str(why.value) == (str(raises) or type(raises).__name__)
    going.turn.interrupts()
    going.ends()
