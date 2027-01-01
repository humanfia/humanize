"""A model called through litellm, driven by `LiteLLMAgent` against a loopback endpoint.

No CLI here: a turn is one streamed chat completion from this process, sent by litellm to the
OpenAI-compatible endpoint `OPENAI_BASE_URL` names -- which is an `Endpoint` on the loopback.
The conversation is a file of Humanize's own, so a second turn is the first one's messages sent
again with the new prompt on the end.
"""

from __future__ import annotations

import dataclasses
import json
import threading
import traceback
from typing import TYPE_CHECKING, Any

import litellm
import pytest
from pydantic import BaseModel

from hmz.coganchor.agents import Failed, ReflectiveTool
from hmz.coganchor.agents.event import Unrecoverable
from hmz.coganchor.backends import trouble
from hmz.coganchor.fence import Fence
from litellm_driver.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
    LiteLLMSession,
)
from tests.support.coganchor.doubles_core import Run
from tests.support.doubles_agents import Endpoint, kinds, serving
from tests.support.homes import setting

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_programs import starting
from ..support.harness_talk import Talk, agent, homed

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


class ContextWindowExceededError(Exception):
    """As litellm calls a conversation that is too long."""


@pytest.mark.usefixtures("endpoint")
@pytest.mark.parametrize(
    ("key", "why", "kind"),
    [
        ("x", ContextWindowExceededError("too long"), Unrecoverable),
        ("sk-its-own", RuntimeError("no: sk-its-own"), Unrecoverable),
        ("sk-its-own", OSError("no: sk-its-own"), Failed),
        ("sk-its-own", ValueError("no such thing"), ValueError),
    ],
)
def test_a_failure_is_of_its_kind_and_shows_no_key_of_an_account(
    monkeypatch: pytest.MonkeyPatch, key: str, why: Exception, kind: type[Exception]
) -> None:
    """Nor does what is printed of the errors it came of."""

    def fails(*_: object, **__: object) -> None:
        raise why

    def signs(*_: object) -> dict[str, object]:
        return {"api_key": key}

    monkeypatch.setattr(litellm, "completion", fails)
    monkeypatch.setattr(LiteLLMSession, "_credentials", signs)

    with pytest.raises(kind) as failed:
        LiteLLMAgent(CONFIG).new()("one")

    assert type(failed.value) is kind
    printed = "".join(traceback.format_exception(failed.value))
    is_said = "sk-its-own" in "".join(
        one for one in printed.splitlines() if not one.startswith("    ")
    )
    assert not is_said


@pytest.mark.usefixtures("endpoint")
def test_a_placeholder_for_a_key_changes_no_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One of a gateway that takes any: a word of a character is in every other one."""
    said = "AuthenticationError: Error code: 401 - denied"

    def fails(*_: object, **__: object) -> None:
        raise type("AuthenticationError", (Exception,), {})(said.partition(": ")[2])

    def signs(*_: object) -> dict[str, object]:
        return {"api_key": "1"}

    monkeypatch.setattr(litellm, "completion", fails)
    monkeypatch.setattr(LiteLLMSession, "_credentials", signs)

    with pytest.raises(Failed) as failed:
        LiteLLMAgent(CONFIG).new()("one")

    assert failed.value.stderr == said
    assert trouble("litellm", failed.value.stderr) == "refused"


# ------------------------------------------------- one whose owner starts what CLIs there are

#: An account's key, which is to be sent to its gateway and be said nowhere else.
_KEY = "sk-of-the-account-alone"


def _asks(url: str, api: str = "openai", key: str = _KEY) -> dict[str, Any]:
    account = {
        "cli": "litellm",
        "name": "gate",
        "way": f"{api}-gateway",
        "env": {
            "LITELLM_GATEWAY_URL": url,
            "LITELLM_GATEWAY_KEY": key,
            "LITELLM_GATEWAY_API": api,
        },
    }
    return agent(harness="litellm", model=f"{api}/x", effort="", account=account)


@pytest.fixture
def owner(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Owner]:
    del endpoint
    homed(tmp_path, monkeypatch)
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    with starting(Owner(BUILTIN / "litellm"), tmp_path) as held:
        yield held


def test_an_owner_is_asked_to_start_nothing_and_says_where_a_conversation_is(
    owner: Owner, endpoint: Endpoint, tmp_path: Path
) -> None:
    kept = tmp_path / "run"
    talk = Talk(owner, tmp_path / "work", agent=_asks(endpoint.url), sessions=str(kept))
    assert talk.turn(prompt="one")["text"] == "one"
    assert talk.turn(prompt="two")["text"] == "two"

    assert [one["content"] for one in endpoint.asked[-1]["messages"]] == [
        "one",
        "one",
        "two",
    ]
    (log,) = kept.glob("litellm/sessions/*.jsonl")
    header, *_ = (json.loads(one) for one in log.read_text("utf-8").splitlines())
    assert header["cwd"] == str(tmp_path / "work")
    named = {method.partition(".")[0] for method, _ in owner.heard}
    assert not named & {"process", "home", "work"}


def test_a_key_is_sent_to_its_own_gateway_and_said_nowhere(
    owner: Owner, endpoint: Endpoint, tmp_path: Path
) -> None:
    """Of two accounts in one process, whether their turns are answered or refused."""
    keys = (_KEY, f"{_KEY}-too")
    for at, key in enumerate(keys):
        asks = _asks(endpoint.url, "anthropic", key)
        talk = Talk(owner, tmp_path / "work", f"s{at}", agent=asks)
        talk.turn(prompt="one")
        talk.start(prompt="unfinished").refused()

    assert tuple(dict.fromkeys(endpoint.keys)) == keys
    # Asked before it is asserted: a failure prints neither the log nor what was heard.
    is_said = _KEY in repr(owner.heard) or _KEY.encode() in owner.log
    assert not is_said
    files = [one for one in tmp_path.rglob("*") if one.is_file()]
    is_kept = any(_KEY.encode() in one.read_bytes() for one in files)
    assert files
    assert not is_kept
