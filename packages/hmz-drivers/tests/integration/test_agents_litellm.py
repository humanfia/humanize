"""A model called through litellm, driven by `LiteLLMAgent` against a loopback endpoint.

No CLI here: a turn is one streamed chat completion from this process, sent by litellm to the
OpenAI-compatible endpoint `OPENAI_BASE_URL` names -- which is an `Endpoint` on the loopback.
The conversation is a file of Humanize's own, so a second turn is the first one's messages sent
again with the new prompt on the end.
"""

from __future__ import annotations

import dataclasses
import threading
from typing import TYPE_CHECKING

import litellm
import pytest
from pydantic import BaseModel

from hmz.coganchor.agents import Failed
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.model.reflective import ReflectiveTool
from hmz.harnessdrivers.builtin.litellm.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)
from tests.support.coganchor.doubles_core import Run
from tests.support.doubles_agents import Endpoint, kinds, serving
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

CONFIG = LiteLLMAgentConfig(model="openai/stand-in", effort="")


class Shape(BaseModel):
    value: str


class Word(BaseModel):
    word: str


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> Iterator[Endpoint]:
    for held in serving():
        monkeypatch.setenv("OPENAI_BASE_URL", held.url)
        monkeypatch.setenv("OPENAI_API_BASE", held.url)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-stand-in")
        yield held


def test_a_turn_says_what_it_thought_said_and_spent(endpoint: Endpoint) -> None:
    said = list(LiteLLMAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "text", "result"]
    assert said[0].text == "thinking about hello"
    assert said[-1].text == "hello"
    assert dict(said[-1].tokens) == {"openai/stand-in": 18}
    assert said[-1].spent.output == 7
    (asked,) = endpoint.asked
    assert asked["model"] == "stand-in"
    assert asked["stream"] is True
    assert asked["messages"] == [{"role": "user", "content": "hello"}]


def test_a_second_turn_sends_the_conversation_so_far(endpoint: Endpoint) -> None:
    agent = LiteLLMAgent(CONFIG)
    session = agent.new()

    assert session("one") == "one"
    assert session("two") == "two"

    assert endpoint.asked[1]["messages"] == [
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "one"},
        {"role": "user", "content": "two"},
    ]
    assert agent.opened == [session.id]


def test_a_session_of_a_restricted_agent_is_held_by_the_agent_itself(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    del endpoint
    fence = Fence.of(
        rules=[("/", "read"), (".", "write")],
        online=False,
        workdir=str(tmp_path),
        home=str(tmp_path),
    )
    agent = LiteLLMAgent(dataclasses.replace(CONFIG, fence=fence))
    agent.epic = run = Run(tmp_path)
    session = agent.new()

    session("one")
    session("two")

    # Its turns run nothing a fence could hold, and leave nothing within anything's reach:
    # said once, as it was opened, and never again.
    assert run.holders == [(session.id, {"kind": "native", "limitations": []})]


def test_a_fork_carries_the_conversation_and_goes_its_own_way(
    endpoint: Endpoint,
) -> None:
    session = LiteLLMAgent(CONFIG).new()
    session("one")

    child = session.fork()
    assert child("two") == "two"
    assert session("three") == "three"

    assert child.id != session.id
    assert [one["content"] for one in endpoint.asked[2]["messages"]] == [
        "one",
        "one",
        "three",
    ]


def test_a_turn_held_to_a_shape_answers_with_the_object(endpoint: Endpoint) -> None:
    session = LiteLLMAgent(CONFIG).new()

    assert session("shaped", schema=Shape) == Shape(value="shaped")
    assert endpoint.asked[0]["response_format"]["type"] == "json_schema"


def test_a_tool_of_the_flows_is_called_and_its_answer_sent_back(
    endpoint: Endpoint,
) -> None:
    heard: list[str] = []

    def shout(said: Word) -> str:
        heard.append(said.word)
        return said.word.upper()

    session = LiteLLMAgent(CONFIG).new()
    session.offers([ReflectiveTool("shout", "Says a word louder.", shout, Word)])

    said = list(session.stream('use shout {"word": "hi"}'))

    assert heard == ["hi"]
    assert kinds(said)[0] == "tool"
    assert said[-1].text == "the tool said HI"
    assert dict(said[-1].tokens) == {"openai/stand-in": 36}
    first, second = endpoint.asked
    assert first["tools"][0]["function"]["name"] == "shout"
    assert second["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "call-1",
        "content": "HI",
    }
    # The next turn carries the call and its answer: the model knows what it did.
    assert session("again") == "again"
    assert [one["role"] for one in endpoint.asked[2]["messages"]] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
    ]


def test_a_refused_request_is_a_failed_turn_leaving_nothing_open(
    endpoint: Endpoint,
) -> None:
    agent = LiteLLMAgent(CONFIG)
    session = agent.new()

    with pytest.raises(Failed, match="it could not finish"):
        session("unfinished")
    assert agent.opened == []


# Far short of the 600s a turn would wait without the cut, and long enough for litellm's
# first import on a cold CI runner, which alone can take several seconds.
@pytest.mark.timeout(30)
def test_an_endpoint_gone_silent_is_given_up_on_by_the_watchdog(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        LiteLLMAgent(CONFIG).new()("hang")


@pytest.mark.timeout(30)
def test_a_read_no_cut_can_free_is_given_up_on_all_the_same(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A read that closing the answer does not wake, as a socket shut under it on macOS
    # sometimes does not: the turn must end without waiting on it.
    setting("watchdog", value=1)
    released = threading.Event()

    def stuck(**asked: object) -> Iterator[object]:
        del asked
        released.wait()
        yield from ()

    monkeypatch.setattr(litellm, "completion", stuck)

    try:
        with pytest.raises(Failed):
            LiteLLMAgent(CONFIG).new()("hang")
    finally:
        released.set()
