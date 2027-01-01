"""`hmz.harnessdrivers._engine.watchdog`: the clock a turn runs under.

The ladder itself is climbed a tick a second against a real process, which is the integration
suite's to watch; here is everything about the clock a turn can be asked without one.
"""

from __future__ import annotations

import contextlib
import threading
import types
from typing import TYPE_CHECKING

import pytest

from hmz.harnessdrivers._engine import backends
from hmz.harnessdrivers._engine.event import Question
from hmz.harnessdrivers._engine.watchdog import WATCHDOG, Watchdog, held
from tests.support.harness.doubles_core import Scripted
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Generator

    from hmz.harnessdrivers._engine.base import AgentBase, SessionBase
    from hmz.harnessdrivers._engine.event import Event


def _silence(backend: str) -> float:
    """How long a turn of that backend may say nothing."""
    watch = Watchdog(Scripted(backend=backend).new())
    return watch._silence  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


def test_silence_is_what_the_backend_wrote_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claude = backends.named("claude")
    assert claude is not None
    assert _silence("claude") == claude.silence
    assert _silence("never-heard-of-it") == backends.UNKNOWN.silence


@pytest.mark.parametrize(("said", "window"), [(12.5, 12.5), (0, 0.0), (-1, -1.0)])
def test_the_setting_overrides_every_backend(said: float, window: float) -> None:
    setting(WATCHDOG, value=said)
    assert _silence("claude") == window


def test_an_unreadable_override_is_ignored() -> None:
    setting(WATCHDOG, value="soon")
    claude = backends.named("claude")
    assert claude is not None
    assert _silence("claude") == claude.silence


@pytest.mark.parametrize("window", [0.0, 3600.0])
def test_a_quiet_turn_that_ends_on_its_own_is_left_alone(window: float) -> None:
    session = Scripted().new()
    with Watchdog(session, window=window) as watch:
        watch.saw()
        with watch.held(), watch.held():
            watch.saw()
        assert watch.wedged() is None
    assert watch.wedged() is None


def test_what_the_turn_raised_is_what_comes_out() -> None:
    session = Scripted().new()
    with pytest.raises(OSError, match="pipe"), Watchdog(session, window=3600.0):
        raise OSError("pipe")


def test_held_stops_every_running_clock_of_an_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped: list[Watchdog] = []
    holds = Watchdog.held

    @contextlib.contextmanager
    def holding(self: Watchdog) -> Generator[None]:
        stopped.append(self)
        with holds(self):
            yield

    monkeypatch.setattr(Watchdog, "held", holding)
    agent = Scripted()
    first, second, _idle = agent.new(), agent.new(), agent.new()
    with (
        Watchdog(first, window=3600.0) as ticking,
        Watchdog(second, window=0.0),  # a clock turned off is not running
        held(agent),
    ):
        assert stopped == [ticking]
    with held(Scripted()):
        pass
    assert stopped == [ticking]


def test_a_backend_that_speaks_while_a_person_is_asked_is_timed_from_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 0.0
    monkeypatch.setattr(
        "hmz.harnessdrivers._engine.watchdog.time",
        types.SimpleNamespace(monotonic=lambda: now),
    )
    monkeypatch.setattr("hmz.harnessdrivers._engine.watchdog._TICK", 0.01)
    agent = Scripted()
    session = agent.new()
    noticed: list[str] = []
    looked = threading.Event()

    def told(_agent: AgentBase, _session: SessionBase | None, event: Event) -> None:
        if event.kind == "notice":
            noticed.append(event.text)
            looked.set()

    agent.watch(told)
    with Watchdog(session, window=10.0) as watch:

        def ask(question: Question) -> str:
            nonlocal now
            del question
            now += 10.0  # the person takes ten seconds over it,
            watch.saw()  # the backend says something meanwhile,
            now += 5.0  # and the person answers five seconds after that
            return "blue"

        agent.ask = ask
        assert agent.asked(Question("which?")) == "blue"
        # The five seconds after it spoke were the person's, so its window runs from the
        # answer, at 15, and is out by 25 -- not by 35, which is where it would be with the
        # ten seconds before it spoke counted a second time.
        now = 30.0
        assert looked.wait(5)
    assert noticed == ["double has said nothing for 15s"]
