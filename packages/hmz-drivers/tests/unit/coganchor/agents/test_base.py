"""`hmz.coganchor.agents.base`: an agent is structure, a session the history it runs on.

Driven through `doubles_core.Scripted`, the smallest public subclass there is: what a turn goes
through on its way -- moments, budgets, watchers, meters, shapes, failures -- is the base
classes' own, whatever the backend.
"""

from __future__ import annotations

import gc
import json
import os
import stat
import threading
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn, cast

import pytest
from pydantic import BaseModel

from hmz.coganchor import nous
from hmz.coganchor._internal.model.accounts import Provider
from hmz.coganchor._internal.model.reflective import ReflectiveCommand, ReflectiveTool
from hmz.coganchor.agents import AcpAgentConfig
from hmz.coganchor.agents.allowance import Allowance, Ledger
from hmz.coganchor.agents.base import (
    KEEPING,
    KEPT,
    WINDOW,
    AgentBase,
    CommandSessionBase,
    Meter,
    SessionBase,
    StreamSessionBase,
    fenced_blocks,
    identifying,
)
from hmz.coganchor.agents.config import AgentConfig, Budget, Unserved
from hmz.coganchor.agents.event import (
    BetweenTurns,
    Event,
    Failed,
    Question,
    Stopped,
    Unrecoverable,
    Usage,
)
from hmz.coganchor.agents.hooks import Moment, Occasion, Verdict
from hmz.coganchor.agents.skills import Loaded
from tests.support.coganchor.doubles_core import (
    PromptGoal,
    Scripted,
    Steered,
    Turns,
    answering,
    heard,
)
from tests.support.coganchor.doubles_u4 import Spawner
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Iterator, Mapping
    from pathlib import Path

    from hmz.coganchor.agents.metering import Charge


class _Verdict(BaseModel):
    done: bool
    why: str = ""


def _said(*events: Event, named: str = "") -> Any:
    """A script whose every turn says these events, naming the session once it lands."""

    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        if named:
            session.names(named)
        return events

    return script


def _failing(error: Exception) -> Any:
    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del session, prompt
        raise error

    return script


def _kinds(events: list[Event]) -> list[tuple[str, str]]:
    return [(one.kind, one.text) for one in events]


# -- the meter -------------------------------------------------------------------------


def test_a_fresh_meter_has_spent_nothing() -> None:
    meter = Meter()
    assert dict(meter.spent()) == {"input": 0.0, "output": 0.0}
    assert meter.juice() == 0.0


def test_a_meter_adds_what_was_spent_and_ignores_nothing() -> None:
    meter = Meter()
    meter.spend(Usage())
    meter.spend(Usage(input=3, output=4))
    meter.spend(Usage(output=1, cache_read=2))
    assert dict(meter.spent()) == {"input": 3, "output": 5, "cache_read": 2}


def test_a_meter_adds_long_context_tokens_beside_the_kinds() -> None:
    meter = Meter()
    meter.spend(Usage({"input": 10.0}, tiered={"input>5": 10.0}))
    meter.spend(Usage({"input": 3.0}))
    meter.spend(Usage({"input": 7.0}, tiered={"input>5": 7.0}))
    assert dict(meter.spent()) == {"input": 20.0, "output": 0.0}
    assert meter.spent().tiered == {"input>5": 17.0}


def test_a_meter_adds_one_hour_cache_writes_beside_the_kinds() -> None:
    meter = Meter()
    meter.spend(Usage({"cache_write": 10.0}, hour=4.0))
    meter.spend(Usage({"cache_write": 5.0}, hour=1.0))
    # Which cache some writes went to, said once they were counted: no turn, and kept.
    meter.spend(Usage(hour=2.0))
    assert dict(meter.spent()) == {"input": 0.0, "output": 0.0, "cache_write": 15.0}
    assert meter.spent().hour == 7.0


def test_a_meters_rate_is_over_the_window() -> None:
    meter = Meter()
    now = time.monotonic() + 10 * WINDOW  # the run is older than any window asked about
    meter.spend(Usage(output=600), now=now - WINDOW - 1)  # outside the window
    meter.spend(Usage(input=30, output=60), now=now - 10)
    rate = meter.rate(over=60, now=now)
    assert (rate.input, rate.output) == (0.5, 1.0)
    assert meter.rate(over=0, now=now).output == 0.0


def test_a_young_meters_rate_is_over_its_whole_life() -> None:
    meter = Meter()
    began = time.monotonic()
    meter.spend(Usage(output=100), now=began)
    rate = meter.rate(over=WINDOW, now=began + 10)
    assert rate.output == pytest.approx(10, rel=0.1)


def test_juice_is_output_per_turn_of_the_model() -> None:
    meter = Meter()
    now = time.monotonic() + 10 * WINDOW
    meter.spend(Usage(output=100), now=now - 3)
    meter.spend(Usage(output=300), now=now - 2)
    meter.spend(Usage(output=200), now=now - 1, turn=False)  # a settling up
    assert meter.juice(now=now) == 300.0
    assert meter.juice(over=0.5, now=now) == 0.0


# -- a turn ----------------------------------------------------------------------------


def test_a_turn_answers_stripped_and_is_heard_whole() -> None:
    agent = Scripted(
        script=_said(
            Event(kind="text", text="looking"),
            Event(kind="tool", text="Read a.py"),
            Event(kind="result", text="  answer \n"),
            named="s-1",
        ),
        name="worker",
    )
    said = heard(agent)
    session = agent.new()
    with pytest.raises(RuntimeError, match="has not run a turn"):
        _ = session.id
    assert session.named is None
    assert session("go") == "answer"
    assert _kinds(said) == [
        ("begins", "go"),
        ("text", "looking"),
        ("tool", "Read a.py"),
        ("result", "  answer \n"),
        ("ends", ""),
    ]
    assert (session.id, session.named) == ("s-1", "s-1")
    assert agent.opened == ["s-1"]
    assert agent.id == "worker"


def test_a_watcher_is_told_which_session_said_it() -> None:
    agent = Scripted()
    told: list[tuple[AgentBase, SessionBase | None]] = []
    agent.watch(lambda who, where, _: told.append((who, where)))
    assert agent.watched
    session = agent.new()
    session("go")
    assert {where for _, where in told} == {session}
    assert {who for who, _ in told} == {agent}


def test_a_watcher_that_raises_fails_nothing_and_the_next_watcher_still_hears() -> None:
    agent = Scripted()
    heard: list[str] = []

    def broken(*_: object) -> NoReturn:
        raise KeyError("x")

    agent.watch(broken)
    agent.watch(lambda _agent, _session, event: heard.append(event.kind))
    assert agent("one") == "done"
    assert agent("two") == "done"
    assert heard.count("result") == 2


def test_a_stream_yields_what_the_agent_said_ending_on_the_result() -> None:
    agent = Scripted(script=_said(Event("text", "a"), Event("result", "b")))
    assert _kinds(list(agent.new().stream("x"))) == [("text", "a"), ("result", "b")]


def test_a_turn_with_no_result_answers_nothing() -> None:
    agent = Scripted(script=_said(Event("text", "talking only")))
    assert agent("x") == ""


def test_spending_lands_on_the_session_and_the_agent() -> None:
    agent = Scripted(script=_said(Event("result", "a", spent=Usage(input=2, output=8))))
    first, second = agent.new(), agent.new()
    first("x")
    first("y")
    second("z")
    assert dict(first.spent()) == {"input": 4, "output": 16}
    assert dict(agent.spent()) == {"input": 6, "output": 24}
    assert first.juice() == 8.0
    assert agent.juice() == 8.0
    assert first.rate().output > 0
    assert agent.rate().output > 0


def test_words_waiting_for_the_agent_go_with_the_next_prompt() -> None:
    agent = Scripted()
    agent.waiting = lambda: ["also this", "and this"]
    session = agent.new()
    session("task")
    assert session.told == ["task\n\nalso this\n\nand this"]


# -- moments ---------------------------------------------------------------------------


def test_the_moments_of_a_conversation() -> None:
    agent = Scripted(
        script=_said(Event("tool", "Bash ls -la"), Event("result", "done"), named="s")
    )
    fired: list[Occasion] = []
    for moment in (
        Moment.SESSION_START,
        Moment.USER_PROMPT_SUBMIT,
        Moment.PRE_TOOL_USE,
        Moment.STOP,
        Moment.SESSION_END,
    ):
        agent.hooks.on(moment, fired.append)
    session = agent.new()
    session("one")
    session("two")
    session.close()
    session.close()
    assert [one.moment for one in fired] == [
        Moment.SESSION_START,
        Moment.USER_PROMPT_SUBMIT,
        Moment.PRE_TOOL_USE,
        Moment.STOP,
        Moment.USER_PROMPT_SUBMIT,
        Moment.PRE_TOOL_USE,
        Moment.STOP,
        Moment.SESSION_END,
    ]
    tool = fired[2]
    assert (tool.tool, tool.about, tool.agent) == ("Bash", "ls -la", agent.id)
    assert fired[3].said == "done"


def test_a_session_that_never_started_never_ends() -> None:
    agent = Scripted()
    ended: list[Occasion] = []
    agent.hooks.on(Moment.SESSION_END, ended.append)
    agent.new().close()
    assert ended == []


def test_a_refused_prompt_is_answered_without_a_turn() -> None:
    agent = Scripted()
    agent.hooks.on(
        Moment.USER_PROMPT_SUBMIT, lambda _: Verdict(refused=True, because="not now")
    )
    session = agent.new()
    assert session("go") == "not now"
    assert session.told == []


def test_what_a_hook_adds_goes_with_the_prompt() -> None:
    agent = Scripted()
    agent.hooks.on(Moment.USER_PROMPT_SUBMIT, lambda _: Verdict(adds="mind the tests"))
    session = agent.new()
    session("go")
    assert session.told == ["go\n\nmind the tests"]


def test_a_refused_stop_sends_the_agent_on() -> None:
    agent = Scripted()
    again: list[int] = []

    def keep_going(occasion: Occasion) -> Verdict | None:
        again.append(occasion.again)
        if occasion.again < 2:
            return Verdict(refused=True, because=f"go on {occasion.again}")
        return None

    agent.hooks.on(Moment.STOP, keep_going)
    session = agent.new()
    assert session("start") == "done"
    assert session.told == ["start", "go on 0", "go on 1"]
    assert again == [0, 1, 2]


def test_a_refused_stop_with_nothing_to_say_lets_it_stop() -> None:
    agent = Scripted()
    agent.hooks.on(Moment.STOP, lambda _: Verdict(refused=True))
    session = agent.new()
    session("start")
    assert session.told == ["start"]


def test_subagents_fire_their_moments() -> None:
    class Swarm(Scripted):
        moments: ClassVar[frozenset[Moment]] = frozenset(Moment)

    agent = Swarm(
        script=_said(
            Event("subagent", "helper look around", whose="h1"),
            Event("subagent-ends", "helper", whose="h1"),
            Event("result", "done"),
        )
    )
    fired: list[Occasion] = []
    agent.hooks.on(Moment.SUBAGENT_START, fired.append)
    agent.hooks.on(Moment.SUBAGENT_STOP, fired.append)
    agent("go")
    assert [(one.moment, one.tool, one.about, one.under) for one in fired] == [
        (Moment.SUBAGENT_START, "helper", "look around", "h1"),
        (Moment.SUBAGENT_STOP, "helper", "", "h1"),
    ]


# -- failures --------------------------------------------------------------------------


def test_a_backend_whose_turn_will_not_start_fails_as_a_turn_that_could_not_run() -> (
    None
):
    class Absent(Turns):
        """A backend whose turn raises before it hands back anything to read."""

        def _stream(
            self, prompt: str, *, schema: type[BaseModel] | None = None
        ) -> Iterator[Event]:
            raise FileNotFoundError(2, "No such file or directory", "double")

    with pytest.raises(Failed) as failed:
        Scripted(session=Absent)("go")
    assert failed.value.returncode == 127


def test_a_failed_turn_raises() -> None:
    agent = Scripted(script=_failing(Failed(1, ["double"], "", "it broke")))
    said = heard(agent)
    with pytest.raises(Failed, match="it broke"):
        agent("go")
    assert said[-1].kind == "ends"


def test_a_failed_turn_is_suppressed_when_asked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    agent = Scripted(script=_failing(Failed(1, ["double"], "", "it broke")))
    assert agent("go", suppress=True) == ""
    assert agent("go", suppress=True, schema=_Verdict) is None
    assert "it broke" in capsys.readouterr().err


def test_a_watched_agent_says_nothing_of_a_suppressed_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    agent = Scripted(script=_failing(Failed(1, ["double"], "", "it broke")))
    heard(agent)
    assert agent("go", suppress=True) == ""
    assert capsys.readouterr().err == ""


def test_an_unrecoverable_turn_is_never_suppressed() -> None:
    agent = Scripted(script=_failing(Unrecoverable(1, ["double"], "", "too long")))
    with pytest.raises(Unrecoverable):
        agent("go", suppress=True)


def test_a_stopped_agent_takes_no_turn() -> None:
    agent = Scripted()
    session = agent.new()
    assert not agent.stopped
    agent.stop()
    assert agent.stopped
    with pytest.raises(Stopped, match="was stopped"):
        session("go", suppress=True)
    with pytest.raises(Stopped):
        agent.prompted()


# -- shapes ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        '{"done": true, "why": "tests pass"}',
        'Here:\n```json\n{"done": true, "why": "tests pass"}\n```',
        'I think {"done": true, "why": "tests pass"} is it.',
    ],
)
def test_a_shaped_turn_answers_with_the_model(answer: str) -> None:
    agent = Scripted(script=answering(answer))
    session = agent.new()
    assert session("done?", schema=_Verdict) == _Verdict(done=True, why="tests pass")
    assert session.told[0].startswith("done?\n\nAnswer with JSON")
    assert '"done"' in session.told[0]
    assert session.shaped == [_Verdict]


def test_a_backend_held_to_a_shape_is_not_asked_in_the_prompt() -> None:
    agent = Scripted(script=answering('{"done": false}'), session=Steered)
    session = agent.new()
    assert agent("x", schema=_Verdict) == _Verdict(done=False)
    session("done?", schema=_Verdict)
    assert session.told == ["done?"]


def test_an_answer_out_of_shape_fails_the_turn() -> None:
    agent = Scripted(script=answering("no idea"))
    with pytest.raises(ValueError, match="did not answer as a _Verdict"):
        agent("done?", schema=_Verdict)
    assert agent("done?", schema=_Verdict, suppress=True) is None


@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("```JSON", "```"),
        ("```jsonc", "```"),
        ("``` json", "```"),
        ("~~~json", "~~~"),
        ("````json", "````"),
    ],
)
def test_a_shaped_turn_reads_the_first_valid_fenced_block(
    opening: str, closing: str
) -> None:
    answer = (
        f'Result:\n{opening}\n{{"done": true}}\n{closing}\n'
        'Previous result:\n```json\n{"done": false}\n```'
    )
    agent = Scripted(script=answering(answer))
    assert agent("done?", schema=_Verdict) == _Verdict(done=True)


def test_a_shaped_turn_keeps_backticks_inside_a_json_string() -> None:
    answer = 'The {result}:\n````json\n{"done": true, "why": "```"}\n````'
    agent = Scripted(script=answering(answer))
    assert agent("done?", schema=_Verdict) == _Verdict(done=True, why="```")


def test_backticks_on_one_line_are_a_code_span_not_a_block() -> None:
    answer = 'Here: ```json {"done": true}``` as asked.'
    assert fenced_blocks(answer) == []
    agent = Scripted(script=answering(answer))
    assert agent("done?", schema=_Verdict) == _Verdict(done=True)


def test_a_fence_left_open_runs_to_the_end() -> None:
    answer = 'I set {done}:\n```json\n{"done": true}\n'
    assert fenced_blocks(answer) == ['{"done": true}\n']
    agent = Scripted(script=answering(answer))
    assert agent("done?", schema=_Verdict) == _Verdict(done=True)


def test_a_fence_right_under_an_html_tag_is_still_a_block() -> None:
    answer = 'I set {done}:\n<details>\n```json\n{"done": true}\n```\n</details>'
    assert fenced_blocks(answer) == ['{"done": true}\n']


def test_prose_braces_do_not_hide_a_fenced_answer() -> None:
    answer = 'I set {done}:\n```JSON\n{"done": true}\n```'
    agent = Scripted(script=answering(answer))
    assert agent("done?", schema=_Verdict) == _Verdict(done=True)


# -- effort and budget -----------------------------------------------------------------


def test_effort_follows_the_agent_unless_the_session_says_otherwise() -> None:
    agent = Scripted(AgentConfig(model="m", effort="high"), backend="claude")
    session = agent.new()
    assert (agent.effort, session.effort) == ("high", "high")
    agent.effort = "low"
    assert session.effort == "low"
    session.effort = "max"
    assert (agent.effort, session.effort) == ("low", "max")
    session.effort = ""
    agent.effort = ""
    assert session.effort == "high"


@pytest.mark.parametrize("effort", ["auto", ""])
def test_auto_effort_is_no_rung(effort: str) -> None:
    agent = Scripted(AgentConfig(model="m", effort=effort))
    assert agent.effort == ""
    assert agent.new().effort == ""


def test_a_driver_can_assign_its_live_model() -> None:
    class Switching(Turns):
        def choose(self, model: str) -> None:
            self.model = model

    session = Switching(Scripted(), None)
    session.choose("other")
    assert session.model == "other"
    assert list(session.stream("go", effort="high"))[-1].text == "done"


def test_a_fork_during_a_turn_inherits_only_the_persistent_effort() -> None:
    agent = Scripted(backend="claude", script=_forking())
    parent = agent.new()
    parent("seed")
    turn = parent.stream("think", effort="high")
    next(turn)
    assert parent.effort == "high"
    child = parent.fork()
    list(turn)
    assert child.effort == parent.effort == ""


@pytest.mark.parametrize(
    ("effort", "error"),
    [("bogus", Unserved), (False, TypeError), (0, TypeError), (42, TypeError)],
)
def test_invalid_effort_leaves_the_turn_and_its_fork_untouched(
    effort: Any, error: type[Exception]
) -> None:
    agent = Scripted(backend="claude", session=Steered, script=_forking())
    session = agent.new()
    session("seed")
    session.effort = "low"
    child = session.fork()
    events = heard(agent)

    with pytest.raises(error):
        next(session.stream("bad turn", effort=effort))
    with pytest.raises(error):
        session.pursue("bad goal", effort=effort, suppress=True)

    assert events == []
    assert session.told == ["seed"]
    assert session.effort == "low"
    # The fork can still open only if neither call advanced its parent.
    assert child("continue") == "done"


def test_overlapping_streams_cannot_replace_or_leak_the_turn_effort() -> None:
    session = Scripted(backend="claude", script=_said(Event("text", "working"))).new()
    first = cast("Generator[Event]", session.stream("first", effort="high"))
    second = cast("Generator[Event]", session.stream("second", effort="max"))
    next(first)
    with pytest.raises(RuntimeError, match="still being taken"):
        next(second)
    with pytest.raises(RuntimeError, match="still being taken"):
        session.pursue("goal", effort="max")
    assert session.effort == "high"
    assert session.told == ["first"]
    first.close()
    second.close()
    assert session.effort == ""
    list(session.stream("next"))
    assert session.told == ["first", "next"]


def test_a_prompt_goal_takes_the_session_pin_before_a_turn_request() -> None:
    session = Scripted(
        backend="claude",
        session=PromptGoal,
        script=lambda turn, _: [Event("result", turn.effort)],
    ).new()
    assert session.pursue("think", effort="high") == "high"
    session.effort = "low"
    assert session.pursue("session", effort="high") == "low"
    assert session("next") == "low"


def test_an_aborted_turn_preserves_an_explicit_auto() -> None:
    agent = Scripted(AgentConfig(model="m", effort="high"), backend="claude")
    session = agent.new()
    session.effort = "auto"
    with pytest.raises(NotImplementedError):
        session.pursue("impossible", effort="max")
    assert session.effort == ""


def test_a_rung_off_the_ladder_is_refused_wherever_it_arrives() -> None:
    with pytest.raises(Unserved, match="cannot be asked to think at 'bogus'"):
        Scripted(AgentConfig(model="m", effort="bogus"), backend="claude")
    agent = Scripted(backend="claude")
    with pytest.raises(Unserved):
        agent.effort = "bogus"
    with pytest.raises(Unserved):
        agent.new().effort = "bogus"
    assert agent.effort == ""


def test_the_budget_is_the_agents_unless_the_session_says_otherwise() -> None:
    capped = Budget(output=10)
    agent = Scripted(AgentConfig(model="m", effort="", budget=capped))
    session = agent.new()
    assert session.budget is capped
    session.budget = Budget()
    assert session.budget == Budget()
    session.budget = None
    assert session.budget is capped


def _overspends() -> Any:
    return _said(
        Event("text", "part one", spent=Usage(output=10)),
        Event("result", "the answer"),
    )


@pytest.mark.parametrize("when", ["next-response", "immediately"])
def test_a_spent_budget_cuts_the_turn_short(when: str) -> None:
    agent = Scripted(script=_overspends())
    said = heard(agent)
    session = agent.new()
    session.budget = Budget(output=5, when=when)
    assert session("go") == "the answer"
    notices = [one.text for one in said if one.kind == "notice"]
    assert notices == [
        "cutting the turn off: 5 output tokens spent",
        "turn cut off: 5 output tokens",
    ]


def test_a_turn_the_backend_cut_short_answers_with_what_was_said() -> None:
    agent = Scripted(
        script=_said(
            Event("text", "part one"),
            Event("result", "part one", cut="the model's maximum of output tokens"),
            named="s1",
        )
    )
    said = heard(agent)
    session = agent.new()
    assert session("go") == "part one"
    assert session.id == "s1"
    notices = [one.text for one in said if one.kind == "notice"]
    assert notices == ["turn cut off: the model's maximum of output tokens"]


def test_a_spent_budget_that_fails_fails_for_good() -> None:
    agent = Scripted(script=_overspends())
    session = agent.new()
    session.budget = Budget(output=5, then="fail")
    with pytest.raises(Unrecoverable, match="turn cut off"):
        session("go", suppress=True)


def test_a_budget_not_reached_leaves_the_turn_alone() -> None:
    agent = Scripted(script=_overspends())
    said = heard(agent)
    session = agent.new()
    session.budget = Budget(output=100, seconds=600)
    assert session("go") == "the answer"
    assert [one for one in said if one.kind == "notice"] == []


def test_a_budget_is_per_turn() -> None:
    agent = Scripted(script=_said(Event("result", "a", spent=Usage(output=4))))
    said = heard(agent)
    session = agent.new()
    session.budget = Budget(output=5)
    session("one")
    session("two")
    assert [one for one in said if one.kind == "notice"] == []


@pytest.fixture
def moved(monkeypatch: pytest.MonkeyPatch) -> tuple[Scripted, Scripted]:
    """An agent whose turns are all taken by a stand-in."""
    agent, stand_in = Scripted(), Scripted(backend="other")

    def elsewhere(_: str) -> Scripted:
        return stand_in

    monkeypatch.setattr(agent, "stand_in", elsewhere)
    return agent, stand_in


def test_a_stand_in_spends_one_turn_budget_across_a_refused_stop(
    moved: tuple[Scripted, Scripted],
) -> None:
    agent, stand_in = moved
    stand_in.script = _said(Event("result", "a", spent=Usage(output=3)))
    agent.hooks.on(
        Moment.STOP,
        lambda occasion: Verdict(refused=not occasion.again, because="more"),
    )
    session = agent.new()
    session.budget = Budget(output=5, then="fail")

    with pytest.raises(Unrecoverable, match="5 output tokens"):
        session("go")
    assert session.spent().output == 6


def test_a_stand_ins_reader_and_settlement_count_without_cutting_off_a_response(
    moved: tuple[Scripted, Scripted],
) -> None:
    agent, stand_in = moved
    said = heard(agent)

    def script(there: Turns, prompt: str) -> Iterable[Event]:
        there.reports(Usage(output=5), checks=False)
        there.reports(Usage(output=2), turn=False)
        assert not any(one.kind == "notice" for one in said)
        yield Event("result", prompt)

    stand_in.script = script
    session = agent.new()
    session.budget = Budget(output=5, then="fail")

    with pytest.raises(Unrecoverable, match="5 output tokens"):
        session("go")
    assert session.spent().output == session.juice() == 7


@pytest.mark.parametrize("checks", [True, False], ids=["settlement", "deferred"])
@pytest.mark.parametrize("retry", [True, False], ids=["retry", "fallback"])
def test_a_failed_stand_in_that_spent_the_budget_gets_no_more_attempts(
    monkeypatch: pytest.MonkeyPatch, checks: bool, retry: bool
) -> None:
    attempts: list[AgentBase] = []
    failure = Failed(1, ["codex"], stderr="failed after spending")

    def opened(place: AgentBase) -> Charge:
        attempts.append(place)
        return lambda _models, _counting, _billing: None

    def original(there: Turns, prompt: str) -> Iterable[Event]:
        del there, prompt
        raise Failed(1, ["claude"], fault="refused")

    def first(there: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        there.reports(Usage(output=5), turn=False, checks=checks)
        raise failure

    agent = Scripted(backend="claude", script=original)
    one = Scripted(backend="codex", script=first)
    two = Scripted(backend="kimi")
    places = {place.spec: place for place in (agent, one, two)}
    monkeypatch.setattr(agent, "stand_in", places.get)
    nous.then(agent.spec, [one.spec] if retry else [one.spec, two.spec])
    if retry:
        nous.retrying(one.spec, 1, "none", 0)
    session = agent.new()
    session.bills(opened)
    session.budget = Budget(output=5)

    with pytest.raises(Failed) as raised:
        session("go")
    assert raised.value is failure
    assert attempts == [agent, one]
    assert session.spent().output == one.spent().output == 5


def test_a_failed_attempts_deferred_spending_prevents_retry_without_a_cut() -> None:
    failure = Failed(1, ["codex"])

    def fails(there: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        try:
            raise failure
        finally:
            there.reports(Usage(output=6), turn=False, checks=False)

    agent = Scripted(backend="codex", script=fails)
    nous.retrying(agent.spec, 1, "none", 0)
    session = agent.new()
    session.budget = Budget(output=5, when="immediately")

    with pytest.raises(Failed) as raised:
        session("go")
    assert raised.value is failure
    assert session.told == ["go"]
    assert session.spent().output == 6


def test_a_stand_in_cut_off_mid_turn_keeps_its_words_and_conversation(
    moved: tuple[Scripted, Scripted],
) -> None:
    agent, stand_in = moved

    def script(there: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        there.tells("s1")
        yield Event("text", "so far")
        there.reports(Usage(output=5))
        if there.interrupted:
            raise Failed(-15, ["other"])
        pytest.fail("the stand-in began another request")

    stand_in.script = script
    session = agent.new()
    session.budget = Budget(output=5)

    assert session("go") == "so far"
    assert session.id == "s1"
    assert session.spent().output == 5


def test_a_stand_in_starts_the_next_turn_with_a_fresh_budget(
    moved: tuple[Scripted, Scripted],
) -> None:
    agent, stand_in = moved
    stand_in.script = _said(Event("result", "a", spent=Usage(output=4)))
    session = agent.new()
    session.budget = Budget(output=5, then="fail")

    assert session("one") == "a"
    assert session("two") == "a"
    assert session.spent().output == 8


def test_interrupting_a_session_with_no_turn_running_does_nothing() -> None:
    agent = Scripted()
    said = heard(agent)
    session = agent.new()
    session.interrupt(why="enough")
    session.cut(why="enough")
    assert said == []


def test_interrupting_a_turn_ends_it_on_what_was_said() -> None:
    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        yield Event("text", "half")
        session.interrupt(why="enough")
        session.interrupt(why="again")  # once is what is said
        yield Event("result", "never mind")

    agent = Scripted(script=script)
    said = heard(agent)
    assert agent("go") == "never mind"
    assert [one.text for one in said if one.kind == "notice"] == [
        "cutting the turn off: enough",
        "turn cut off: again",
    ]


def test_a_turn_cut_off_by_a_failure_answers_with_what_it_said() -> None:
    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        yield Event("text", "so far")
        session.interrupt(why="stop")
        raise Failed(-9, ["double"])

    agent = Scripted(script=script)
    assert agent("go") == "so far"


def test_closing_a_session_ends_its_turn_on_what_was_said() -> None:
    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        yield Event("text", "so far")
        session.close()
        # What closing does to the process the turn is running in.
        raise Failed(-15, ["double"])

    agent = Scripted(script=script)
    said = heard(agent)
    session = agent.new()
    assert session("go") == "so far"
    assert session.told == ["go"]
    assert [one.text for one in said if one.kind == "notice"] == [
        "turn cut off: the session was closed"
    ]


def test_closing_a_session_ends_the_pause_before_another_try() -> None:
    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del session, prompt
        yield Event("text", "so far")
        # A rate limit, which is half a minute's pause before the next try.
        raise Failed(1, ["double"], fault="throttled")

    agent = Scripted(script=script)
    session = agent.new()
    pausing = threading.Event()

    def told(_agent: AgentBase, _session: SessionBase | None, event: Event) -> None:
        if event.kind == "notice":  # the pause, said as it starts
            pausing.set()

    agent.watch(told)
    answered: list[str] = []
    turn = threading.Thread(target=lambda: answered.append(session("go")), daemon=True)
    turn.start()
    assert pausing.wait(10)
    session.close()
    turn.join(10)
    assert answered == ["so far"]
    assert session.told == ["go"]


def test_closing_a_session_while_its_stop_hook_decides_keeps_the_answer() -> None:
    agent = Scripted()
    said = heard(agent)
    session = agent.new()

    def keep_going(occasion: Occasion) -> Verdict:
        del occasion
        # Closed while the hook is still deciding whether to send the agent on.
        session.close()
        return Verdict(refused=True, because="go on")

    agent.hooks.on(Moment.STOP, keep_going)
    assert session("start") == "done"
    assert session.told == ["start"]
    assert [one.text for one in said if one.kind == "notice"] == [
        "turn cut off: the session was closed"
    ]


# -- words put in mid-turn -------------------------------------------------------------


def test_a_backend_that_cannot_be_talked_to_mid_turn_says_so() -> None:
    with pytest.raises(NotImplementedError, match="cannot be talked to mid-turn"):
        Scripted().new().interject("also")


def test_the_book_of_words_put_in() -> None:
    session = Scripted().new()
    ticket = session.steering("first")
    assert ticket
    assert session.steering("second", "t-2") == "t-2"
    assert session.took(ticket) == "first"
    assert session.took(ticket) is None
    session.unsteered("second")
    session.unsteered("never said")
    assert session.took("t-2") is None


# -- tools and skills ------------------------------------------------------------------


def test_tools_are_refused_by_a_backend_that_cannot_take_them() -> None:
    tool = ReflectiveTool(name="t", about="a tool", call=lambda: None)
    session = Scripted().new()
    with pytest.raises(NotImplementedError, match="tool of a flow's own"):
        session.offers([tool])
    session.offers(None)
    session.offers([])
    assert session.tools == ()


def test_tools_offered_are_the_agents_until_the_session_closes() -> None:
    tool = ReflectiveTool(name="t", about="a tool", call=lambda: None)
    agent = Scripted(session=Steered)
    session = agent.new()
    session.offers([tool])
    assert session.tools == (tool,)
    assert agent.toolbox.offered() == (tool,)
    session.offers(None)
    assert agent.toolbox.empty()
    session.offers([tool])
    session.close()
    assert session.tools == ()
    assert agent.toolbox.empty()


def test_command_lines_are_refused_by_a_backend_with_no_shell() -> None:
    class Shellless(Turns):
        takes_clis: ClassVar[bool] = False

    cli = ReflectiveTool(
        "tix",
        "Tickets.",
        mode="cli",
        commands=(ReflectiveCommand("go", "Go.", lambda: None),),
    )
    session = Scripted(session=Shellless).new()
    with pytest.raises(NotImplementedError, match="no shell"):
        session.shelves([cli])
    session.shelves(None)
    session.shelves([])
    assert session.clis == ()
    assert Scripted().new().takes_clis


def test_a_tool_is_offered_or_shelved_by_its_mode_alone() -> None:
    tool = ReflectiveTool("t", "A tool.", lambda: None)
    cli = ReflectiveTool("c", "A program.", lambda: None, mode="cli")
    session = Scripted(session=Steered).new()
    with pytest.raises(ValueError, match="cli-mode tools are shelved, not offered"):
        session.offers([cli])
    with pytest.raises(ValueError, match="mcp-mode tools are offered, not shelved"):
        session.shelves([tool])
    assert (session.tools, session.clis) == ((), ())


def test_a_session_carries_the_flows_skills_it_was_told(tmp_path: Path) -> None:
    agent = Scripted()
    agent.loads([Loaded("a", tmp_path), Loaded("b", tmp_path), Loaded("c", tmp_path)])
    assert [one.name for one in agent.loaded] == ["a", "b", "c"]
    session = agent.new()
    assert session.skills == ("a", "b", "c")
    session.loads(["c", "a", "nope", "a"])
    assert session.skills == ("a", "c")
    session.loads(None)
    assert session.skills == ("a", "b", "c")


# -- where a session works, and its forks ----------------------------------------------


def test_a_session_works_where_it_was_opened(tmp_path: Path) -> None:
    agent = Scripted()
    assert agent.new(tmp_path).cwd == str(tmp_path)
    assert Scripted().new().cwd == os.path.abspath(os.getcwd())  # noqa: PTH100, PTH109


def test_a_backend_with_no_fork_refuses_one() -> None:
    session = Scripted().new()
    assert not session.forks
    with pytest.raises(NotImplementedError, match="no way of carrying"):
        session.fork()


def _forking() -> Any:
    count = iter(range(1, 100))

    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        session.names(f"s-{next(count)}")
        return [Event("result", "done")]

    return script


def test_a_fork_needs_a_conversation_to_carry() -> None:
    session = Scripted(backend="claude", script=_forking()).new()
    assert session.forks
    with pytest.raises(RuntimeError, match="has not run a turn"):
        session.fork()


def test_a_fork_is_a_second_conversation_from_here(tmp_path: Path) -> None:
    agent = Scripted(backend="claude", script=_forking(), session=Steered)
    tool = ReflectiveTool(name="t", about="a tool", call=lambda: None)
    parent = agent.new(tmp_path)
    parent("read the code")
    parent.effort = "max"
    parent.budget = Budget(output=99)
    parent.loads(["x"])
    parent.offers([tool])
    child = parent.fork()
    assert child is not parent
    assert (child.cwd, child.effort, child.budget, child.tools) == (
        str(tmp_path),
        "max",
        Budget(output=99),
        (tool,),
    )
    assert child.named is None
    child("try this way")
    assert child.id != parent.id
    assert agent.opened == [parent.id, child.id]


def test_a_fork_taken_after_the_parent_moved_on_is_refused() -> None:
    agent = Scripted(backend="claude", script=_forking())
    parent = agent.new()
    parent("one")
    child = parent.fork()
    parent("two")
    with pytest.raises(RuntimeError, match="taken a turn since"):
        child("too late")


def test_a_fork_that_landed_back_in_its_parent_is_refused() -> None:
    agent = Scripted(backend="claude", script=answering(named="same"))
    parent = agent.new()
    parent("one")
    with pytest.raises(RuntimeError, match="fork landed back"):
        parent.fork()("two")


def test_a_fork_into_another_backends_agent_is_refused() -> None:
    agent = Scripted(backend="claude", script=_forking())
    parent = agent.new()
    parent("one")
    with pytest.raises(ValueError, match="same backend"):
        parent.fork(into=Scripted(backend="codex"))
    other = Scripted(backend="claude", script=_forking())
    assert parent.fork(into=other).named is None


def test_a_fork_into_another_directory_needs_a_backend_that_can(tmp_path: Path) -> None:
    agent = Scripted(backend="claude", script=_forking())
    parent = agent.new()
    parent("one")
    with pytest.raises(NotImplementedError, match="another directory"):
        parent.fork(cwd=tmp_path)


# -- a conversation kept elsewhere, carried on -----------------------------------------


class _Run:
    """What a run is to an agent it drives: where it keeps sessions, and what it writes down."""

    def __init__(self, keeps: Path) -> None:
        self.at = keeps
        self.said: list[tuple[str, str]] = []

    @property
    def keeps(self) -> Path:
        return self.at

    def opened(
        self,
        agent: AgentBase,
        session: str,
        parent: str = "",
        *,
        holder: Mapping[str, Any] | None = None,
    ) -> None:
        del agent, holder
        self.said.append((session, parent))

    def held(self, agent: AgentBase, session: str, holder: Mapping[str, Any]) -> None:
        del agent, session, holder


def _runs(agent: AgentBase, run: _Run) -> None:
    """Has a run drive an agent, whose owner keeps the sessions of its CLI with the run's."""
    agent.epic = run
    runs = replace(agent.owned.runs, kept=str(run.at / agent.backend))
    agent.owned = replace(agent.owned, runs=runs)


#: What the Claude conversation `_claude_kept` keeps was told.
TOLD = '{"said": "the codeword is papaya"}\n'


def _claude_kept(at: Path) -> Path:
    """A Claude conversation as a run kept it, beside one of somebody else's."""
    project = at / "projects" / "-where-it-was-had"
    (project / "told" / "subagents").mkdir(parents=True)
    (project / "told.jsonl").write_text(TOLD)
    (project / "told.jsonl").chmod(0o600)
    (project / "told" / "subagents" / "agent-1.jsonl").write_text("{}\n")
    (project / "somebody-else.jsonl").write_text("{}\n")
    return project


def test_a_recalled_conversation_is_brought_in_as_a_fork_of_it_takes_its_first_turn(
    tmp_path: Path,
) -> None:
    """Copied where it sat, as the fork's first turn starts and not before, and left as it was.

    Not before: a run attaches itself to the agent after the session is made, and settles
    only then where the agent keeps its sessions.
    """
    project = _claude_kept(tmp_path / "snapshot")
    agent = Scripted(backend="claude", script=_forking())
    child = agent.recall("told", tmp_path / "snapshot", tmp_path).fork()
    run = _Run(tmp_path / "epic")
    _runs(agent, run)
    assert not run.at.exists()
    assert child.named is None

    child("what was the codeword?")

    assert agent.kept() == run.at / "claude"
    brought = run.at / "claude" / "projects" / "-where-it-was-had"
    assert (brought / "told.jsonl").read_text() == TOLD
    assert stat.S_IMODE((brought / "told.jsonl").stat().st_mode) == 0o600
    assert (brought / "told" / "subagents" / "agent-1.jsonl").is_file()
    assert not (brought / "somebody-else.jsonl").exists()
    assert (project / "told.jsonl").read_text() == TOLD
    assert child.id != "told"
    assert run.said == [(child.id, "told")]
    assert agent.opened == [child.id]


def test_a_conversation_cut_from_another_is_recalled_with_its_whole_line(
    tmp_path: Path,
) -> None:
    """Codex reads a thread forked from another back only with that other beside it."""
    day = tmp_path / "snapshot" / "sessions" / "2026" / "10" / "03"
    day.mkdir(parents=True)

    def rollout(ident: str, parent: str = "") -> str:
        meta = {"id": ident, **({"forked_from_id": parent} if parent else {})}
        name = f"rollout-2026-10-03T00-00-00-{ident}.jsonl"
        (day / name).write_text(json.dumps({"type": "session_meta", "payload": meta}))
        return name

    line = {rollout("first"), rollout("second", "first"), rollout("third", "second")}
    rollout("somebody-else")
    agent = Scripted(backend="codex", script=_forking())
    child = agent.recall("third", tmp_path / "snapshot").fork()
    _runs(agent, _Run(tmp_path / "epic"))

    child("go on")

    brought = tmp_path / "epic" / "codex" / "sessions" / "2026" / "10" / "03"
    assert {path.name for path in brought.iterdir()} == line


def test_a_first_turn_that_could_not_bring_the_conversation_in_tries_again(
    tmp_path: Path,
) -> None:
    _claude_kept(tmp_path / "snapshot")
    (tmp_path / "taken").write_text("a file, where the run's directory would be")
    agent = Scripted(backend="claude", script=_forking())
    child = agent.recall("told", tmp_path / "snapshot").fork()
    run = _Run(tmp_path / "taken" / "epic")
    _runs(agent, run)

    with pytest.raises(RuntimeError, match="cannot be carried on"):
        child("one")
    run.at = tmp_path / "epic"
    _runs(agent, run)
    child("two")

    brought = run.at / "claude" / "projects" / "-where-it-was-had"
    assert (brought / "told.jsonl").read_text() == TOLD
    assert run.said == [(child.id, "told")]


def test_one_copy_is_brought_in_for_every_fork_carrying_it_on(tmp_path: Path) -> None:
    _claude_kept(tmp_path / "snapshot")
    agent = Scripted(backend="claude", script=_forking())
    run = _Run(tmp_path / "epic")
    _runs(agent, run)
    first = agent.recall("told", tmp_path / "snapshot").fork()
    second = agent.recall("told", tmp_path / "snapshot").fork()

    first("one way")
    second("another")

    brought = run.at / "claude" / "projects" / "-where-it-was-had"
    assert (brought / "told.jsonl").read_text() == TOLD
    assert run.said == [(first.id, "told"), (second.id, "told")]


#: What the conversation `_claude_kept` keeps went on to be told, after that copy was taken.
LATER = TOLD + '{"said": "forget the codeword"}\n'


@pytest.mark.parametrize("keeping", ["the run", "the CLI's own home"])
def test_a_conversation_kept_otherwise_where_it_is_brought_in_is_left_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keeping: str
) -> None:
    """Another copy is the run's own, or the user's, and is refused before any is copied."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "home"))
    into = tmp_path / ("epic/claude" if keeping == "the run" else "home")
    _claude_kept(tmp_path / "snapshot")
    held = into / "projects" / "-where-it-was-had" / "told.jsonl"
    held.parent.mkdir(parents=True)
    held.write_text(LATER)
    agent = Scripted(backend="claude", script=_forking())
    child = agent.recall("told", tmp_path / "snapshot").fork()
    run = _Run(tmp_path / "epic")
    if keeping == "the run":
        _runs(agent, run)
    else:
        agent.epic = run

    with pytest.raises(RuntimeError, match="another copy of conversation told is kept"):
        child("what was the codeword?")

    assert agent.kept() == into
    assert held.read_text() == LATER
    assert not (held.parent / "told").exists(), "nothing of it copied"
    assert run.said == []


def test_a_conversation_kept_as_it_stands_is_recalled_from_there(
    tmp_path: Path,
) -> None:
    """Only its own files, laid out as they sat, and recalled as they were when kept."""
    agent = Scripted(backend="claude", script=_forking())
    session = agent.new(tmp_path)
    _runs(agent, _Run(tmp_path / "epic"))
    session("the codeword is papaya")
    home = agent.kept()
    assert home is not None
    project = home / "projects" / "-where-it-was-had"
    project.mkdir(parents=True)
    (project / f"{session.id}.jsonl").write_text(TOLD)
    (project / "somebody-else.jsonl").write_text("{}\n")

    session.keep(tmp_path / "snapshot")
    (project / f"{session.id}.jsonl").write_text(LATER)

    kept = tmp_path / "snapshot" / "projects" / "-where-it-was-had"
    assert sorted(one.name for one in kept.iterdir()) == [f"{session.id}.jsonl"]
    assert (kept / f"{session.id}.jsonl").read_text() == TOLD
    later = Scripted(backend="claude", script=_forking())
    later("a conversation of its own first, so that the fork is not named s-1 too")
    child = later.recall(session.id, tmp_path / "snapshot").fork()
    _runs(later, _Run(tmp_path / "later"))
    child("what was the codeword?")
    brought = later.kept()
    assert brought is not None
    assert (
        brought / "projects" / "-where-it-was-had" / f"{session.id}.jsonl"
    ).read_text() == TOLD


def test_what_is_kept_beside_a_clis_sessions_is_no_conversation_of_them(
    tmp_path: Path,
) -> None:
    """A copy kept under `.kept` holds the id too, and is no file of the conversation."""
    agent = Scripted(backend="claude", script=_forking())
    session = agent.new(tmp_path)
    _runs(agent, _Run(tmp_path / "epic"))
    session("the codeword is papaya")
    home = agent.kept()
    assert home is not None
    project = home / "projects" / "-where-it-was-had"
    project.mkdir(parents=True)
    (project / f"{session.id}.jsonl").write_text(TOLD)
    session.keep(home / KEPT / "first")

    session.keep(tmp_path / "second")

    kept = sorted(
        one.relative_to(tmp_path / "second").as_posix()
        for one in (tmp_path / "second").rglob("*")
        if one.is_file()
    )
    assert kept == [f"projects/-where-it-was-had/{session.id}.jsonl"]


def test_a_link_named_for_a_conversation_is_neither_kept_nor_brought_in(
    tmp_path: Path,
) -> None:
    """A link among its files, as an agent could leave where its CLI keeps sessions, is none.

    Not kept, wherever it leads; nor brought in from a kept copy by a fork carrying it on; nor
    is a kept copy recalled through a link to it.
    """
    secret = tmp_path / "secret"
    secret.write_text("not the agent's\n")
    agent = Scripted(backend="claude", script=_forking())
    session = agent.new(tmp_path)
    _runs(agent, _Run(tmp_path / "epic"))
    session("the codeword is papaya")
    home = agent.kept()
    assert home is not None
    project = home / "projects" / "-where-it-was-had"
    project.mkdir(parents=True)
    (project / f"{session.id}.jsonl").write_text(TOLD)
    (project / f"{session.id}.key").symlink_to(secret)

    session.keep(tmp_path / "snapshot")

    kept = tmp_path / "snapshot" / "projects" / "-where-it-was-had"
    assert sorted(one.name for one in kept.iterdir()) == [f"{session.id}.jsonl"]
    (kept / f"{session.id}.again").symlink_to(secret)
    later = Scripted(backend="claude", script=_forking())
    later("a conversation of its own first, so that the fork is not named s-1 too")
    child = later.recall(session.id, tmp_path / "snapshot").fork()
    _runs(later, _Run(tmp_path / "later"))
    child("what was the codeword?")
    brought = later.kept()
    assert brought is not None
    landed = brought / "projects" / "-where-it-was-had"
    assert sorted(one.name for one in landed.iterdir()) == [f"{session.id}.jsonl"]
    (tmp_path / "linked").symlink_to(tmp_path / "snapshot")
    with pytest.raises(RuntimeError, match="which is a link"):
        later.recall(session.id, tmp_path / "linked")


def test_a_conversation_is_kept_only_once_it_is_one(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="has not run a turn"):
        Scripted(backend="claude", script=_forking()).new().keep(tmp_path)
    session = Scripted(script=_forking()).new()
    session("hello")
    with pytest.raises(NotImplementedError, match="no way of carrying"):
        session.keep(tmp_path)


def test_a_conversation_nothing_kept_is_not_kept(tmp_path: Path) -> None:
    agent = Scripted(backend="claude", script=_forking())
    session = agent.new(tmp_path)
    _runs(agent, _Run(tmp_path / "epic"))
    session("hello")
    with pytest.raises(RuntimeError, match=f"no conversation {session.id} under"):
        session.keep(tmp_path / "snapshot")
    assert not (tmp_path / "snapshot").exists()


def test_a_conversation_is_recalled_only_from_where_it_was_kept(tmp_path: Path) -> None:
    _claude_kept(tmp_path / "snapshot")

    with pytest.raises(RuntimeError, match="no conversation another under"):
        Scripted(backend="claude").recall("another", tmp_path / "snapshot")
    with pytest.raises(NotImplementedError, match="no way of carrying"):
        Scripted().recall("told", tmp_path / "snapshot")


# -- goals -----------------------------------------------------------------------------


def test_a_backend_with_no_goals_says_so() -> None:
    with pytest.raises(NotImplementedError, match="no goal feature"):
        Scripted().pursue("ship it")


def test_a_goal_is_pursued_where_the_backend_has_them() -> None:
    agent = Scripted(session=Steered)
    assert agent.goals_enabled
    assert agent.pursue("ship it") == "pursued ship it"
    agent.disable_goals()
    assert not agent.goals_enabled
    with pytest.raises(RuntimeError, match="goals are disabled"):
        agent.new().pursue("ship it", suppress=True)


def test_a_failed_goal_is_suppressed_when_asked() -> None:
    class Failing(Steered):
        def _pursue(self, objective: str) -> str:
            raise Failed(1, [objective])

    agent = Scripted(session=Failing)
    assert agent.pursue("x", suppress=True) == ""
    with pytest.raises(Failed):
        agent.pursue("x")


def test_a_goal_or_turn_is_refused_on_the_thread_of_a_turn_still_being_taken() -> None:
    """Whose attempt what the backend reports goes to would otherwise be the newcomer's."""

    def told(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        session.tells("live")
        yield Event(kind="text", text="working")
        yield Event(kind="result", text="done")

    session = Scripted(session=Steered, script=told).new()
    turn = session.stream("x")
    said = [next(turn)]

    with pytest.raises(RuntimeError, match="still being taken"):
        session.pursue("ship it")
    with pytest.raises(RuntimeError, match="still being taken"):
        next(session.stream("y"))
    # And the turn under way is as it was, the name its backend gave it included.
    assert session.named == "live"
    said.extend(turn)
    assert said[-1].text == "done"


def test_a_goal_holds_its_conversation_unless_it_hands_it_to_a_turn() -> None:
    """A watcher of a goal reaching for a turn is refused; a goal taken as a turn is not."""

    class Nested(Steered):
        def _pursue(self, objective: str) -> str:
            return self(objective)

    with pytest.raises(RuntimeError, match="still being taken"):
        Scripted(session=Nested).new().pursue("ship it")
    assert Scripted(session=PromptGoal).new().pursue("ship it") == "done"


def test_goal_turn_preserves_tool_hooks_result_metadata_and_cut() -> None:
    observed: list[str] = []

    def script(_session: Turns, _prompt: str) -> Iterator[Event]:
        yield Event(kind="tool", text="bash ls")
        observed.append("after-tool")
        yield Event(kind="result", text="partial", tokens={"m": 8}, cut="truncated")

    agent = Scripted(session=PromptGoal, script=script)
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda o: observed.append(o.tool))
    agent.hooks.on(Moment.STOP, lambda _o: observed.append("stop"))
    events = heard(agent)

    assert agent.new().pursue("ship it") == "partial"
    assert observed == ["bash", "after-tool"]
    (result,) = [event for event in events if event.kind == "result"]
    assert result.cut == "truncated"
    assert result.tokens == {"m": 8}


# -- the agent -------------------------------------------------------------------------


def test_an_unnamed_agent_gets_a_codename_of_its_own() -> None:
    first, second = Scripted(), Scripted()
    assert first.id != second.id
    assert first.hooks.agent == first.id


def test_a_named_agent_is_called_by_its_name() -> None:
    agent = Scripted(name="mine")
    assert agent.id == "mine"
    assert agent.hooks.agent == "mine"


def test_the_backend_of_a_driver_in_no_table_is_its_class_name() -> None:
    class SomethingNewCLIAgent(AgentBase):
        def new(self, cwd: str | os.PathLike[str] | None = None) -> SessionBase:
            raise NotImplementedError

    assert (
        SomethingNewCLIAgent(AgentConfig(model="m", effort="")).backend
        == "somethingnew"
    )


def test_the_variables_an_agent_is_given_are_on_top_of_its_account_s() -> None:
    agent = Scripted(AgentConfig(model="m1", effort=""), backend="double")
    agent.env_vars = {"KEPT": "1", "GONE": None}
    assert dict(agent.environment()) == {"KEPT": "1"}
    assert agent.hushed() == frozenset({"GONE"})


def test_an_agent_says_where_it_runs() -> None:
    agent = Scripted(AgentConfig(model="m1", effort=""), backend="double")
    assert agent.spec == "double/m1"
    assert agent.provider is None
    assert agent.node().name == ""
    assert dict(agent.environment()) == {}
    assert agent.hushed() == frozenset()
    assert agent.nous == "double/m1"
    assert agent.stand_in("double/m1") is agent


def test_a_tier_or_web_switch_the_backend_cannot_carry_is_refused() -> None:
    with pytest.raises(Unserved, match="service tier 'fast'"):
        Scripted(AgentConfig(model="m", effort="", service_tier="fast"))
    with pytest.raises(Unserved, match="search the web"):
        Scripted(AgentConfig(model="m", effort="", web_search=False))


@pytest.mark.parametrize(
    ("way", "refused"), [("litellm-openai-key", True), ("key", False)]
)
def test_an_account_made_through_the_litellm_gateway_there_was_is_refused(
    monkeypatch: pytest.MonkeyPatch, way: str, *, refused: bool
) -> None:
    from hmz.coganchor import providers

    def find(cli: str, name: str) -> Provider:
        return Provider(cli=cli, name=name, way=way, env={"OPENAI_API_KEY": "k"})

    monkeypatch.setattr(providers, "find", find)
    config = AgentConfig(model="m", effort="", provider="gw")

    if refused:
        with pytest.raises(Unserved, match="LiteLLM gateway Humanize no longer starts"):
            Scripted(config, backend="double")
    else:
        assert Scripted(config, backend="double").config.provider == "gw"


def test_reconfigure_keeps_what_it_had_when_refused() -> None:
    agent = Scripted()
    was = agent.config
    with pytest.raises(Unserved):
        agent.reconfigure(replace(was, service_tier="fast"))
    assert agent.config is was
    better = replace(was, model="m2")
    agent.reconfigure(better)
    assert agent.config is better


def test_a_clone_is_another_agent_set_up_the_same(tmp_path: Path) -> None:
    agent = Scripted(AgentConfig(model="m", effort=""), name="a")
    agent.loads([Loaded("s", tmp_path)])
    agent.allowance = Ledger(Allowance(hours=1), [agent])
    agent("go")
    clone = agent.clone()
    assert type(clone) is Scripted
    assert clone.id != agent.id
    assert (clone.config, clone.loaded) == (agent.config, agent.loaded)
    assert dict(clone.spent()) == {"input": 0, "output": 0}
    assert clone.allowance is agent.allowance
    assert clone in agent.allowance.agents()
    other = agent.clone(config=replace(agent.config, model="m2"), name="b", skills=[])
    assert (other.id, other.config.model, other.loaded) == ("b", "m2", ())


def test_sessions_are_held_weakly() -> None:
    agent = Scripted()
    kept = agent.new()
    agent.new()
    gc.collect()
    assert agent.sessions == [kept]


def test_stopping_closes_every_session() -> None:
    agent = Scripted()
    ended: list[Occasion] = []
    agent.hooks.on(Moment.SESSION_END, ended.append)
    session = agent.new()
    session("go")
    agent.stop()
    assert [one.moment for one in ended] == [Moment.SESSION_END]


def test_a_cli_keeping_sessions_below_its_home_keeps_them_there_unsupervised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kimi's `server/events` is no name a link of its home can stand for."""
    monkeypatch.setattr("hmz.coganchor.providers.redirect.supervises", lambda: False)
    setting(KEEPING, value=True)
    agent = Scripted(backend="kimi")
    agent.epic = _Run(tmp_path / "epic")

    assert agent.kept() != tmp_path / "epic" / "kimi"


def test_where_an_agent_keeps_its_sessions(tmp_path: Path) -> None:
    agent = Scripted()
    assert agent.keeps is None
    assert agent.kept() is None
    agent.keeps = tmp_path
    assert agent.keeps == tmp_path
    # Where they are is for its owner to say.
    assert agent.kept() is None
    runs = replace(agent.owned.runs, kept=str(tmp_path / "double"))
    agent.owned = replace(agent.owned, runs=runs)
    assert agent.kept() == tmp_path / "double"
    agent.keeps = None
    assert agent.keeps is None
    assert KEEPING == "sessions_in_epic"


def test_a_journal_is_told_every_session_opened(tmp_path: Path) -> None:
    class Journal:
        def __init__(self) -> None:
            self.said: list[tuple[str, str]] = []

        @property
        def keeps(self) -> Path:
            return tmp_path

        def opened(
            self,
            agent: AgentBase,
            session: str,
            parent: str = "",
            *,
            holder: Mapping[str, Any] | None = None,
        ) -> None:
            del agent, holder
            self.said.append((session, parent))

        def held(
            self, agent: AgentBase, session: str, holder: Mapping[str, Any]
        ) -> None:
            del agent, session, holder

    journal = Journal()
    agent = Scripted(backend="claude", script=_forking())
    agent.epic = journal
    assert agent.keeps == tmp_path
    parent = agent.new()
    parent("one")
    parent.fork()("two")
    assert journal.said == [("s-1", ""), ("s-2", "s-1")]


class _Naming(Turns):
    """A conversation its backend names as a turn starts, as every driver here has it named."""

    def calls(self, session: str) -> None:
        """Has the backend name this conversation, as a driver does on the line saying so."""
        self._tells(session)


def test_a_session_is_written_into_its_run_as_soon_as_its_backend_names_it(
    tmp_path: Path,
) -> None:
    said: list[tuple[str, str]] = []

    class Journal:
        @property
        def keeps(self) -> Path:
            return tmp_path

        def opened(
            self,
            agent: AgentBase,
            session: str,
            parent: str = "",
            *,
            holder: Mapping[str, Any] | None = None,
        ) -> None:
            del agent, holder
            said.append((session, parent))

        def held(
            self, agent: AgentBase, session: str, holder: Mapping[str, Any]
        ) -> None:
            del agent, session, holder

    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        assert isinstance(session, _Naming)
        assert session.named is None
        session.calls("s-1")
        yield Event(kind="text", text="working on it")
        # Written down while the turn goes, which it never lands, and named so from then.
        assert said == [("s-1", "")]
        assert session.named == "s-1"
        raise Failed(1, ["double"], "", "the turn fell over")

    agent = Scripted(script=script, session=_Naming)
    agent.epic = Journal()
    session = agent.new()
    with pytest.raises(Failed):
        session("one")
    assert said == [("s-1", "")]
    assert agent.opened == []
    # Still what the failed turn went by, so that what it spent is its own: it is not opened.
    assert session.named == "s-1"


def test_a_turn_whose_session_the_run_cannot_write_down_fails_unopened(
    tmp_path: Path,
) -> None:
    class Full:
        @property
        def keeps(self) -> Path:
            return tmp_path

        def opened(
            self,
            agent: AgentBase,
            session: str,
            parent: str = "",
            *,
            holder: Mapping[str, Any] | None = None,
        ) -> None:
            del agent, session, parent, holder
            raise OSError(28, "No space left on device")

        def held(
            self, agent: AgentBase, session: str, holder: Mapping[str, Any]
        ) -> None:
            del agent, session, holder

    def script(session: Turns, prompt: str) -> Iterable[Event]:
        del prompt
        assert isinstance(session, _Naming)
        # Named as the turn goes, on what may be a thread reading the backend: not raised
        # there, but tried again as the turn lands.
        session.calls("s-1")
        session.names("s-1")
        return [Event(kind="result", text="done")]

    agent = Scripted(script=script, session=_Naming)
    agent.epic = Full()
    session = agent.new()
    with pytest.raises(Unrecoverable, match="could not be written"):
        session("one")
    assert agent.opened == []
    with pytest.raises(RuntimeError, match="has not run a turn"):
        _ = session.id


# -- asking the person -----------------------------------------------------------------


def test_asking_with_nobody_there_answers_none() -> None:
    agent = Scripted()
    said = heard(agent)
    notified: list[Occasion] = []
    agent.hooks.on(Moment.NOTIFICATION, notified.append)
    assert agent.asked(Question("which one?")) is None
    assert _kinds(said) == [("asks", "which one?")]
    assert [one.said for one in notified] == ["which one?"]


def test_asking_puts_the_question_to_whoever_drives_the_agent() -> None:
    agent = Scripted()
    agent.ask = lambda question: f"{question.text} -- this one"
    assert agent.asked(Question("which?")) == "which? -- this one"


def test_an_ask_that_fails_is_nobody_answering() -> None:
    agent = Scripted()

    def broken(_: Question) -> NoReturn:
        raise RuntimeError

    agent.ask = broken
    assert agent.asked(Question("which?")) is None


def test_prompted_is_whatever_the_person_says_next() -> None:
    agent = Scripted()
    assert agent.prompted() is None
    agent.prompting = lambda: "next"
    assert agent.prompted() == "next"

    def broken() -> NoReturn:
        raise RuntimeError

    agent.prompting = broken
    assert agent.prompted() is None


# -- many turns at once ----------------------------------------------------------------


def _echo(session: Turns, prompt: str) -> Iterable[Event]:
    del session
    if prompt == "fail":
        raise Failed(1, ["double"])
    return [Event("result", prompt.upper())]


def test_batch_answers_in_the_order_asked() -> None:
    agent = Scripted(script=_echo)
    assert agent.batch([]) == []
    assert agent.batch(["a", "b", "c"], at_once=2) == ["A", "B", "C"]
    assert agent.batch(["a", "fail"], suppress=True) == ["A", ""]
    with pytest.raises(Failed):
        agent.batch(["a", "fail"])


def test_batch_with_a_shape() -> None:
    agent = Scripted(script=answering('{"done": true}'))
    assert agent.batch(["a"], schema=_Verdict) == [_Verdict(done=True)]


def test_batch_new_opens_as_many_as_asked(tmp_path: Path) -> None:
    agent = Scripted()
    opened = agent.batch_new(3, tmp_path)
    assert len(opened) == 3
    assert {one.cwd for one in opened} == {str(tmp_path)}
    assert agent.batch_new(-1) == []


async def test_awaited_turns() -> None:
    agent = Scripted(script=_echo)
    assert await agent.aturn("a") == "A"
    assert await agent.new().aturn("b") == "B"
    assert await agent.abatch([]) == []
    assert await agent.abatch(["c", "d"], at_once=1) == ["C", "D"]
    with pytest.raises(Failed):
        await agent.abatch(["fail"])
    shaped = Scripted(script=answering('{"done": true}'))
    assert await shaped.aturn("x", schema=_Verdict) == _Verdict(done=True)
    assert await shaped.new().aturn("x", schema=_Verdict) == _Verdict(done=True)
    assert await shaped.abatch(["x"], schema=_Verdict) == [_Verdict(done=True)]


async def test_awaited_goals() -> None:
    agent = Scripted(session=Steered)
    assert await agent.apursue("x") == "pursued x"
    assert await agent.new().apursue("y") == "pursued y"


# -- the run's allowance ---------------------------------------------------------------


def test_a_run_over_its_allowance_stops_every_agent() -> None:
    agent = Scripted(script=_said(Event("result", "a", spent=Usage(output=2_000_000))))
    other = Scripted()
    agent.allowance = Ledger(Allowance(tokens=1), [agent, other])
    other.allowance = agent.allowance
    agent("go")  # the turn that ran it out lands, and the run is stopped as it does
    assert agent.stopped
    assert other.stopped
    with pytest.raises(Stopped):
        other("go")


# -- the other two base classes, and what a config class is told -----------------------


def test_the_transport_base_classes_are_abstract() -> None:
    class Command(CommandSessionBase):
        pass

    class Stream(StreamSessionBase):
        pass

    agent = Scripted()
    assert not CommandSessionBase.protocol
    with pytest.raises(TypeError):
        Command(agent)  # pyright: ignore[reportAbstractUsage]
    with pytest.raises(TypeError):
        Stream(agent)  # pyright: ignore[reportAbstractUsage]


class _Echoing(StreamSessionBase):
    """A session held open over a stream, whose agent answers each thing said with its own."""

    def _command(self) -> list[str]:
        return ["echoing"]

    def _write(self, text: str, ticket: str = "") -> str:
        return json.dumps({"text": text, "ticket": ticket}) + "\n"

    def _read(self, line: str) -> Iterator[Event]:
        yield Event(kind="result", text=json.loads(line)["answer"])


def test_a_word_put_in_once_the_turn_has_read_its_last_answer_is_never_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawner = Spawner(monkeypatch)
    spawner.replying(lambda proc, said: proc.say({"answer": f"heard {said['text']}"}))
    agent = Scripted()
    session = _Echoing(agent, tmp_path)
    put: list[str] = []

    def hears(_: AgentBase, __: SessionBase | None, event: Event) -> None:
        # Told the turn's answer once its reader has settled, before the turn ends: where a
        # word said as the agent finishes lands. The agent, still up, would answer one written
        # now as a turn of its own, and the next turn would read that answer as its own.
        if event.kind == "result" and not put:
            try:
                session.interject("late")
            except BetweenTurns:
                put.append("refused")
            else:
                put.append("written")

    agent.watch(hears)
    assert session("first") == "heard first"
    assert put == ["refused"]
    told = spawner.last.stdin
    assert told is not None
    assert [one["text"] for one in told.said] == ["first"]
    assert session("next") == "heard next"
    session.close()


@dataclass(frozen=True, slots=True)
class _OwnConfig(AgentConfig):
    """A config of a harness's own class, as every driven harness's is."""


def test_identifying_names_the_cli_only_for_the_protocol_class() -> None:
    assert identifying(AcpAgentConfig, "mycli") == {"cli": "mycli"}
    assert identifying(_OwnConfig, "claude") == {}
    assert identifying(AgentConfig, "x") == {}
