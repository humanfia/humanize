"""A model called directly through litellm: the call a turn is, and the file it keeps.

litellm itself is stood in for by a module of this test's own, put where `import litellm`
finds it: each turn is one `completion(...)`, recorded, answered with scripted chunks.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import types
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from hmz.drivers._internal.fence import Fence
from hmz.drivers._internal.model.accounts import Provider
from hmz.harnessdrivers._engine import providers
from hmz.harnessdrivers.engine import (
    Failed,
    ReflectiveCommand,
    ReflectiveTool,
    SessionBase,
    Unrecoverable,
)
from litellm_driver.litellm_agent import (
    LOCAL_HEADERS,
    LOCAL_MAP,
    LiteLLMAgent,
    LiteLLMAgentConfig,
    LiteLLMSession,
)
from tests.support.harness.doubles_core import Run

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


#: What every agent here is made with unless a test says otherwise.
_DEFAULTS: dict[str, Any] = {"model": "openai/gpt-x", "effort": ""}


class _LiteLLM(types.ModuleType):
    """`litellm`, as far as a turn reaches into it."""

    def __init__(self) -> None:
        super().__init__("litellm")
        self.calls: list[dict[str, Any]] = []
        self.chunks: list[Any] = []
        #: Answers to give before `chunks`, one a completion, the first first.
        self.answers: list[list[Any]] = []
        self.raising: Exception | None = None
        self.schemas = True
        self.model_cost: dict[str, object] = {}

    def completion(self, **kwargs: Any) -> Iterator[Any]:
        # The messages as they were sent, not the list the turn goes on adding to.
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages") or [])})
        if self.raising is not None:
            raise self.raising
        return iter(self.answers.pop(0) if self.answers else self.chunks)

    def supports_response_schema(self, model: str) -> bool:
        del model
        return self.schemas


class _Wires:
    """`BaseOpenAILLM`, which has no transport to give: OpenAI's client makes its own then."""

    @staticmethod
    def _get_sync_http_client() -> None:
        return None


@pytest.fixture
def litellm(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _LiteLLM:
    """The stand-in, importable as `litellm`, with a home of the test's own."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(LOCAL_MAP, "True")
    monkeypatch.setenv(LOCAL_HEADERS, "True")
    held = _LiteLLM()
    held.chunks = _answer("Hello", " there")
    monkeypatch.setitem(sys.modules, "litellm", held)
    # The one module of it that is imported by name, whether the real one was loaded before or not.
    common = types.ModuleType("litellm.llms.openai.common_utils")
    vars(common)["BaseOpenAILLM"] = _Wires
    monkeypatch.setitem(sys.modules, common.__name__, common)
    return held


def _answer(*pieces: str, thinking: str = "", **usage: Any) -> list[Any]:
    """The chunks one streamed answer comes in, the usage on the last."""
    chunks: list[Any] = []
    if thinking:
        chunks.append({"choices": [{"delta": {"reasoning_content": thinking}}]})
    chunks += [{"choices": [{"delta": {"content": one}}]} for one in pieces]
    chunks.append({"choices": [], "usage": usage or None})
    return chunks


def _agent(tmp_path: Path, **given: Any) -> LiteLLMAgent:
    return LiteLLMAgent(LiteLLMAgentConfig(**_DEFAULTS | given))


def _kept(agent: LiteLLMAgent, session: SessionBase) -> list[dict[str, Any]]:
    kept = agent.kept()
    assert kept is not None
    lines = (kept / "sessions" / f"{session.id}.jsonl").read_text().splitlines()
    return [json.loads(one) for one in lines]


def test_a_turn_is_one_streamed_completion(litellm: _LiteLLM, tmp_path: Path) -> None:
    session = _agent(tmp_path, effort="high").new(tmp_path)
    assert isinstance(session, LiteLLMSession)
    assert session("hi") == "Hello there"
    (call,) = litellm.calls
    assert call["model"] == "openai/gpt-x"
    assert call["messages"] == [{"role": "user", "content": "hi"}]
    assert call["stream"] is True
    assert call["stream_options"] == {"include_usage": True}
    assert call["drop_params"] is True
    assert call["reasoning_effort"] == "high"
    assert "api_key" not in call
    assert "response_format" not in call


def test_no_effort_sends_no_reasoning_effort(litellm: _LiteLLM, tmp_path: Path) -> None:
    _agent(tmp_path).new(tmp_path)("hi")
    assert "reasoning_effort" not in litellm.calls[0]


def test_the_next_turn_sends_the_conversation_so_far(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    agent = _agent(tmp_path)
    session = agent.new(tmp_path)
    session("one")
    litellm.chunks = _answer("second")
    assert session("two") == "second"
    assert litellm.calls[1]["messages"] == [
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "Hello there"},
        {"role": "user", "content": "two"},
    ]
    rows = _kept(agent, session)
    assert rows[0]["type"] == "session"
    assert rows[0]["id"] == session.id
    assert [row["message"]["role"] for row in rows[1:]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_a_turn_says_its_words_and_what_they_cost(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    litellm.chunks = _answer(
        "ok",
        thinking="let me see",
        prompt_tokens=100,
        completion_tokens=7,
        prompt_tokens_details={"cached_tokens": 30},
        cache_creation_input_tokens=10,
    )
    agent = _agent(tmp_path)
    session = agent.new(tmp_path)
    events = list(session.stream("hi"))
    assert [(one.kind, one.text) for one in events[:-1]] == [
        ("reasoning", "let me see"),
        ("text", "ok"),
    ]
    result = events[-1]
    assert (result.kind, result.text) == ("result", "ok")
    assert dict(result.spent) == {
        "input": 60,
        "output": 7,
        "cache_read": 30,
        "cache_write": 10,
    }
    assert result.tokens == {"openai/gpt-x": 107}
    assert session.spent().total == 107
    answer = _kept(agent, session)[-1]["message"]
    assert answer["reasoning"] == "let me see"
    assert answer["usage"]["output"] == 7


class _Shape(BaseModel):
    ok: bool


@pytest.mark.parametrize("held", [True, False])
def test_a_shaped_turn_asks_for_the_schema_and_reads_it_back(
    litellm: _LiteLLM, tmp_path: Path, held: bool
) -> None:
    litellm.schemas = held
    litellm.chunks = _answer('{"ok": true}')
    assert _agent(tmp_path).new(tmp_path)("judge", schema=_Shape) == _Shape(ok=True)
    call = litellm.calls[0]
    assert call["response_format"]["json_schema"]["name"] == "_Shape"
    asked = call["messages"][-1]["content"]
    assert (asked == "judge") is held
    assert asked.startswith("judge")


def test_a_failed_call_is_a_failed_turn_that_opens_nothing(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    litellm.raising = RuntimeError("boom")
    agent = _agent(tmp_path)
    agent.epic = run = Run(tmp_path)
    session = agent.new(tmp_path)
    with pytest.raises(RuntimeError, match="boom"):
        session("hi")
    litellm.raising = KeyError("the model refused")
    with pytest.raises(Failed, match="KeyError") as failed:
        session("hi")
    assert not isinstance(failed.value, Unrecoverable)
    assert session.named is None
    assert session("hi", suppress=True) == ""
    # Nor does the run hear of it: no answer was kept, so there was no session to be the run's.
    assert run.said == []


def test_a_conversation_too_long_for_the_model_is_unrecoverable(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    class ContextWindowExceededError(Exception):
        pass

    litellm.raising = ContextWindowExceededError("too long")
    with pytest.raises(Unrecoverable):
        _agent(tmp_path).new(tmp_path)("hi", suppress=True)


def test_without_litellm_a_turn_says_how_to_install_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(LOCAL_MAP, "True")
    monkeypatch.setenv(LOCAL_HEADERS, "True")
    monkeypatch.setitem(sys.modules, "litellm", None)
    with pytest.raises(ModuleNotFoundError, match="uv sync --extra litellm"):
        _agent(tmp_path).new(tmp_path)("hi")


def test_two_first_turns_at_once_leave_the_environment_as_it_was(
    litellm: _LiteLLM, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("LITELLM_MODE", raising=False)
    inside, never = threading.Event(), threading.Event()
    modes: list[str | None] = []
    imports = importlib.import_module

    def loads(name: str, package: str | None = None) -> types.ModuleType:
        if name != "litellm":
            return imports(name, package)
        modes.append(os.environ.get("LITELLM_MODE"))
        inside.set()
        never.wait(0.2)
        return litellm

    monkeypatch.setattr(importlib, "import_module", loads)
    turns = [_agent(tmp_path).new(tmp_path) for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(turns[0], "hi")
        inside.wait(5)
        second = pool.submit(turns[1], "hi")
        assert first.result(5) == second.result(5) == "Hello there"

    assert modes == ["PRODUCTION", "PRODUCTION"]
    assert "LITELLM_MODE" not in os.environ


@pytest.mark.parametrize("fails", [False, True])
def test_litellm_puts_no_env_file_above_it_into_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fails: bool
) -> None:
    """REQ-HRNDRV-030.

    A litellm that loads one as it is imported unless it is told not to, as the real one does,
    and one that then fails to import: what told it is gone after both.
    """
    monkeypatch.setenv(LOCAL_MAP, "True")
    monkeypatch.setenv(LOCAL_HEADERS, "True")
    monkeypatch.delenv("LITELLM_MODE", raising=False)
    # Put there and taken away again, so that what comes of either here is undone after.
    monkeypatch.setitem(sys.modules, "litellm", None)
    monkeypatch.delitem(sys.modules, "litellm")
    monkeypatch.setenv("HMZ_TEST_OF_A_FILE", "")
    monkeypatch.delenv("HMZ_TEST_OF_A_FILE")
    (tmp_path / ".env").write_text("HMZ_TEST_OF_A_FILE=said\n")
    package = tmp_path / "site" / "litellm"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "import os\n"
        "import pathlib\n"
        "import dotenv\n"
        "if os.getenv('LITELLM_MODE', 'DEV') == 'DEV':\n"
        "    dotenv.load_dotenv(pathlib.Path(__file__).parents[2] / '.env')\n"
        + ("raise ImportError('broken')\n" if fails else "")
        + "def completion(**_):\n"
        "    return iter([{'choices': [{'delta': {'content': 'hi'}}]}])\n"
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path / "site"), *sys.path])
    session = _agent(tmp_path).new(tmp_path)

    if fails:
        with pytest.raises(Failed, match="broken"):
            session("one")
    else:
        assert session("one") == "hi"

    assert "HMZ_TEST_OF_A_FILE" not in os.environ
    assert "LITELLM_MODE" not in os.environ


def _finding(account: Provider) -> Callable[[str, str], Provider]:
    """`hmz.harnessdrivers._engine.providers.find`, for a machine holding that one account."""

    def find(cli: str, name: str) -> Provider:
        del cli, name
        return account

    return find


@pytest.mark.parametrize(
    ("way", "env", "model", "expected", "sent"),
    [
        (
            "openai-key",
            {"OPENAI_API_KEY": "k1"},
            "openai/m",
            {"api_key": "k1"},
            "openai/m",
        ),
        (
            "gateway",
            {
                "LITELLM_GATEWAY_URL": "http://gw",
                "LITELLM_GATEWAY_KEY": "k2",
                "LITELLM_GATEWAY_API": "openai",
            },
            "m",
            {"api_base": "http://gw", "api_key": "k2"},
            "openai/m",
        ),
        (
            "bedrock",
            {"AWS_PROFILE": "p", "AWS_REGION_NAME": "r"},
            "bedrock/m",
            {"aws_profile_name": "p", "aws_region_name": "r"},
            "bedrock/m",
        ),
    ],
)
def test_an_account_is_passed_on_the_call(
    litellm: _LiteLLM,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    way: str,
    env: dict[str, str],
    model: str,
    expected: dict[str, str],
    sent: str,
) -> None:
    account = Provider(cli="litellm", name="acct", way=way, env=env)
    monkeypatch.setattr(providers, "find", _finding(account))
    _agent(tmp_path, model=model, provider="acct").new(tmp_path)("hi")
    call = litellm.calls[0]
    assert call["model"] == sent
    assert {key: call[key] for key in expected} == expected


def test_an_account_made_some_other_way_is_refused(
    litellm: _LiteLLM, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = Provider(cli="litellm", name="acct", way="oauth", env={})
    monkeypatch.setattr(providers, "find", _finding(account))
    with pytest.raises(Failed, match="litellm does not offer"):
        _agent(tmp_path, provider="acct").new(tmp_path)("hi")
    assert litellm.calls == []


def test_an_endpoint_that_says_the_key_back_has_it_said_to_nobody(
    litellm: _LiteLLM,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    env = {"OPENAI_API_KEY": "sk-to-be-hushed"}
    account = Provider(cli="litellm", name="acct", way="openai-key", env=env)
    monkeypatch.setattr(providers, "find", _finding(account))
    litellm.raising = RuntimeWarning("the key sk-to-be-hushed is refused")
    said: list[str] = []
    with pytest.raises(Failed, match="is refused") as refused:
        said += [
            one.text for one in _agent(tmp_path, provider="acct").new().stream("hi")
        ]
    told = [*said, str(refused.value), refused.value.stderr, *capfd.readouterr()]
    is_said = any("sk-to-be-hushed" in one for one in told)
    assert not is_said


def test_a_fork_starts_from_the_conversation_it_was_cut_from(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    agent = _agent(tmp_path)
    parent = agent.new(tmp_path)
    parent("one")
    child = parent.fork()
    litellm.chunks = _answer("forked")
    assert child("two") == "forked"
    assert child.id != parent.id
    assert litellm.calls[-1]["messages"][:2] == [
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "Hello there"},
    ]
    assert _kept(agent, child)[0]["parent"] == parent.id


class _Note(BaseModel):
    text: str


def _calling(*calls: tuple[str, str, str], **usage: Any) -> list[Any]:
    """The chunks of a completion calling tools, each `(id, name, arguments)`.

    The arguments come in two fragments, the second numbered but nameless, as they stream.
    """
    chunks: list[Any] = []
    for at, (marked, name, arguments) in enumerate(calls):
        half = len(arguments) // 2
        opening = {
            "index": at,
            "id": marked,
            "function": {"name": name, "arguments": arguments[:half]},
        }
        rest = {"index": at, "function": {"arguments": arguments[half:]}}
        chunks.append({"choices": [{"delta": {"tool_calls": [opening]}}]})
        chunks.append({"choices": [{"delta": {"tool_calls": [rest]}}]})
    chunks.append({"choices": [], "usage": usage or None})
    return chunks


def test_a_turn_offered_tools_calls_them_until_it_answers(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    noted: list[str] = []

    def remember(said: _Note) -> str:
        noted.append(said.text)
        return "noted"

    tool = ReflectiveTool("remember", "Writes a note down.", remember, _Note)
    litellm.answers = [
        _calling(
            ("c1", "remember", '{"text": "one"}'),
            ("c2", "remember", '{"text": "two"}'),
            prompt_tokens=10,
            completion_tokens=5,
        ),
        _answer("done", prompt_tokens=20, completion_tokens=3),
    ]
    agent = _agent(tmp_path)
    session = agent.new(tmp_path)
    assert LiteLLMSession.takes_tools
    session.offers([tool])
    events = list(session.stream("note"))

    assert noted == ["one", "two"]
    assert [(one.kind, one.text) for one in events] == [
        ("tool", 'remember {"text": "one"}'),
        ("tool", 'remember {"text": "two"}'),
        ("text", "done"),
        ("result", "done"),
    ]
    assert events[-1].tokens == {"openai/gpt-x": 38}
    first, second = litellm.calls
    assert first["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "remember",
                "description": "Writes a note down.",
                "parameters": _Note.model_json_schema(),
            },
        }
    ]
    assert first["messages"] == [{"role": "user", "content": "note"}]
    reached, *answered = second["messages"][1:]
    assert reached["role"] == "assistant"
    assert [one["id"] for one in reached["tool_calls"]] == ["c1", "c2"]
    assert reached["tool_calls"][0]["function"] == {
        "name": "remember",
        "arguments": '{"text": "one"}',
    }
    assert "usage" not in reached
    assert answered == [
        {"role": "tool", "tool_call_id": "c1", "content": "noted"},
        {"role": "tool", "tool_call_id": "c2", "content": "noted"},
    ]
    # Each completion's line carries what that one cost, so the turn's lines add up to it.
    rows = [row["message"] for row in _kept(agent, session)[1:]]
    assert [one["role"] for one in rows] == [
        "user",
        "assistant",
        "tool",
        "tool",
        "assistant",
    ]
    assert [one["usage"]["output"] for one in rows if one["role"] == "assistant"] == [
        5,
        3,
    ]

    # The next turn is sent what the tools were called with and answered.
    litellm.chunks = _answer("again")
    assert session("more") == "again"
    assert litellm.calls[-1]["messages"][:-1] == [
        *second["messages"],
        {"role": "assistant", "content": "done"},
    ]


def test_a_tool_called_wrongly_is_told_so_and_the_turn_goes_on(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    def refuse() -> str:
        raise ValueError("not now")

    litellm.answers = [
        _calling(
            ("c1", "refuse", "{}"),
            ("c2", "missing", "{}"),
            ("c3", "refuse", "{not json"),
        ),
    ]
    litellm.chunks = _answer("gave up")
    session = _agent(tmp_path).new(tmp_path)
    session.offers([ReflectiveTool("refuse", "Refuses.", refuse)])

    assert session("go") == "gave up"
    told = [one["content"] for one in litellm.calls[1]["messages"][2:]]
    assert told[0] == "ValueError: not now"
    assert "no tool called 'missing'" in told[1]
    assert told[2].startswith("the arguments are not JSON")


def test_a_turn_offered_nothing_sends_no_tools(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    session = _agent(tmp_path).new(tmp_path)
    session.offers([ReflectiveTool("t", "A tool.", lambda: None)])
    session.offers(None)
    session("hi")
    assert "tools" not in litellm.calls[0]


def test_a_turn_cut_while_its_tools_run_ends_without_asking_again(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    agent = _agent(tmp_path)
    session = agent.new(tmp_path)

    def stop() -> str:
        session.cut(why="enough")
        return "stopped"

    session.offers([ReflectiveTool("stop", "Stops.", stop)])
    litellm.answers = [_calling(("c1", "stop", "{}"), completion_tokens=4)]
    assert session("go", suppress=True) == ""
    assert len(litellm.calls) == 1
    # No completion came after the tools, so no answer is kept to count it twice.
    rows = [row["message"] for row in _kept(agent, session)[1:]]
    assert [one["role"] for one in rows] == ["user", "assistant", "tool"]


def test_calls_numbered_alike_are_calls_of_their_own(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    def fragment(**piece: Any) -> dict[str, Any]:
        return {"choices": [{"delta": {"tool_calls": [piece]}}]}

    litellm.answers = [
        [
            fragment(index=0, id="a", function={"name": "echo", "arguments": '{"w"'}),
            fragment(index=0, function={"arguments": ': "1"}'}),
            fragment(index=0, id="b", function={"name": "echo", "arguments": "{}"}),
            fragment(id="c", function={"name": "echo", "arguments": ""}),
            fragment(function={"arguments": "{}"}),
        ]
    ]
    litellm.chunks = _answer("ok")
    session = _agent(tmp_path).new(tmp_path)
    session.offers([ReflectiveTool("echo", "Echoes.", lambda: "said")])

    assert session("go") == "ok"
    reached = litellm.calls[1]["messages"][1]["tool_calls"]
    assert [(one["id"], one["function"]["arguments"]) for one in reached] == [
        ("a", '{"w": "1"}'),
        ("b", "{}"),
        ("c", "{}"),
    ]


def test_signed_thinking_is_sent_back_with_the_calls_it_came_with(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    def thinking(**piece: Any) -> dict[str, Any]:
        return {"choices": [{"delta": {"thinking_blocks": [piece]}}]}

    litellm.answers = [
        [
            thinking(type="thinking", thinking="let me "),
            thinking(type="thinking", thinking="look"),
            thinking(type="thinking", signature="sig"),
            *_calling(("c1", "look", "{}")),
        ]
    ]
    litellm.chunks = _answer("seen")
    session = _agent(tmp_path).new(tmp_path)
    session.offers([ReflectiveTool("look", "Looks.", lambda: "nothing")])

    assert session("go") == "seen"
    reached = litellm.calls[1]["messages"][1]
    assert reached["thinking_blocks"] == [
        {"type": "thinking", "thinking": "let me look", "signature": "sig"}
    ]


def test_only_the_conversations_own_tools_are_offered(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    agent = _agent(tmp_path)
    tooled = agent.new(tmp_path)
    tooled.offers([ReflectiveTool("deploy", "Deploys.", lambda: None)])
    agent.new(tmp_path)("judge")
    assert "tools" not in litellm.calls[0]


def test_a_model_that_only_ever_calls_tools_is_given_up_on(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    ran: list[int] = []
    litellm.chunks = _calling(("c1", "again", "{}"))
    agent = _agent(tmp_path)
    session = agent.new(tmp_path)
    session.offers([ReflectiveTool("again", "Again.", lambda: ran.append(1))])

    with pytest.raises(Failed, match="called tools 100 times in one turn"):
        session("go")
    assert len(ran) == 100
    # What its tools did is kept, for a turn taken again to know.
    assert session.id is not None
    assert _kept(agent, session)[-1]["message"]["role"] == "tool"


def test_a_turn_failing_after_its_tools_ran_keeps_them(
    litellm: _LiteLLM, tmp_path: Path
) -> None:
    litellm.answers = [_calling(("c1", "commit", "{}"))]
    committed: list[int] = []

    def commit() -> str:
        committed.append(1)
        litellm.raising = KeyError("the endpoint went away")
        return "committed"

    agent = _agent(tmp_path)
    session = agent.new(tmp_path)
    session.offers([ReflectiveTool("commit", "Commits.", commit)])
    with pytest.raises(Failed, match="went away"):
        session("go")
    assert committed == [1]
    roles = [row["message"]["role"] for row in _kept(agent, session)[1:]]
    assert roles == ["user", "assistant", "tool"]

    litellm.raising = None
    litellm.chunks = _answer("again")
    assert session("go on") == "again"
    assert [one["role"] for one in litellm.calls[-1]["messages"]] == [
        "user",
        "assistant",
        "tool",
        "user",
    ]


def test_it_takes_no_command_lines(tmp_path: Path) -> None:
    session = _agent(tmp_path).new(tmp_path)
    cli = ReflectiveTool(
        "notes",
        "Notes.",
        mode="cli",
        commands=(ReflectiveCommand("add", "Adds.", lambda: None),),
    )
    with pytest.raises(NotImplementedError, match="no shell"):
        session.shelves([cli])


def test_it_fences_nothing_from_outside(tmp_path: Path) -> None:
    rest = _agent(tmp_path).natively(Fence(read=("/x",), write=(), online=False))
    assert rest.open
