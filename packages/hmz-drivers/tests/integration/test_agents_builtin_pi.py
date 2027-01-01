"""`pi_driver`: one pi process in RPC mode, held open across turns."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pytest

from hmz.coganchor import fence, nous
from hmz.coganchor.agents import (
    BetweenTurns,
    Failed,
    Moment,
    ReflectiveTool,
    Verdict,
    driver,
)
from hmz.coganchor.agents.native import NativeCommand
from hmz.coganchor.agents.skills import Loaded
from hmz.coganchor.fence import Fence
from hmz.harnessdrivers._shared.pi import agent as pi_agent
from hmz.harnessdrivers._shared.pi.agent import (
    PiAgent,
    PiAgentConfig,
    PiSession,
    listed,
    spelled,
)
from tests.support import standing
from tests.support.coganchor.doubles_u4 import fenceable
from tests.support.coganchor.doubles_u5 import (
    Process,
    Script,
    configured,
    heard,
    housed,
    line,
    option,
    spawning,
)
from tests.support.daemon.agents_helpers import thinking_rpc

from ..support import client
from ..support.owner_scripted import Scripted

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from hmz.coganchor.agents import Occasion
    from hmz.coganchor.agents.event import Event, Question


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own, so that no `models.json` of whoever runs it is read."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    monkeypatch.delenv("NODE_COMPILE_CACHE", raising=False)


def _agent(**said: Any) -> PiAgent:
    return PiAgent(PiAgentConfig(**configured("anthropic/sonnet", said)))


def _owned(
    tmp_path: Path,
    rules: Sequence[tuple[str, str]] | None = None,
    *,
    online: bool = True,
    afar: bool = False,
    **said: Any,
) -> tuple[PiAgent, Scripted]:
    """An agent whose owner starts its CLI and holds it to those rules, and that owner."""
    agent = _agent(**said)
    heard(agent)
    owner = Scripted(tmp_path / uuid.uuid4().hex, tmp_path / "home/.pi/agent")
    given = tmp_path / "given"
    given.mkdir(exist_ok=True)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    agent.owned = owner.session(work, rules, online=online, afar=afar, given=str(given))
    return agent, owner


def _part(**event: Any) -> str:
    return line({"type": "message_update", "assistantMessageEvent": event})


def _ended(*content: dict[str, Any], **more: Any) -> str:
    return line(
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": list(content),
                "usage": {"input": 5, "output": 2, "cacheRead": 1},
                **more,
            },
        }
    )


_SETTLED = line({"type": "agent_settled"})

#: What pi says in RPC mode for one prompt.
_SAID = (
    line({"type": "response", "command": "prompt", "success": True}),
    _part(type="thinking_end", content="hmm"),
    _part(type="toolcall_start", contentIndex=1, id="c1", toolName="bash"),
    _part(type="toolcall_delta", contentIndex=1, delta='{"command": "ls -la"'),
    _part(
        type="toolcall_end",
        contentIndex=1,
        toolCall={"id": "c1", "name": "bash", "arguments": {"command": "ls -la"}},
    ),
    _part(type="text_end", content="done"),
    "plain words pi printed\n",
    _ended({"type": "text", "text": "done"}),
    _SETTLED,
)


def _rpc(*said: str) -> Callable[[str], Iterable[str]]:
    """Answers every prompt with `said`, and every other line with nothing."""

    def answers(told: str) -> Iterable[str]:
        return said if json.loads(told).get("type") == "prompt" else ()

    return answers


def _told(told: list[str]) -> list[dict[str, Any]]:
    return [json.loads(one) for one in told]


def _turn(session: PiSession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_pi_is_driven_by_its_own_classes() -> None:
    assert driver("pi") == (PiAgent, PiAgentConfig)
    agent = _agent()
    assert agent.backend == "pi"
    assert isinstance(agent.new(), PiSession)
    assert PiAgent.counts == {"input", "output", "cache_read", "cache_write"}
    assert PiSession.steers


@pytest.mark.parametrize("field", ["append_system_prompt", "skill_paths"])
def test_one_entry_where_a_sequence_belongs_is_refused(field: str) -> None:
    with pytest.raises(TypeError, match=field):
        PiAgentConfig(**configured("m", {field: "one entry"}))


@pytest.mark.parametrize("field", ["append_system_prompt", "skill_paths"])
def test_an_entry_saying_nothing_is_refused(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        PiAgentConfig(**configured("m", {field: ("fine", "  ")}))


def test_a_turn_is_a_prompt_line_and_what_pi_says_until_it_settles(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    assert session.named is None

    events = _turn(session, "hello")

    (process,) = spawned
    argv = process.args
    assert argv[:5] == ["pi", "--mode", "rpc", "--model", "anthropic/sonnet"]
    assert "--thinking" not in argv
    assert _told(process.told) == [
        {"type": "get_state", "id": "hmz-default"},
        {"type": "prompt", "message": "hello"},
    ]
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "bash ls -la"),
        ("text", "done"),
        ("result", "done"),
    ]
    assert dict(events[-1].spent) == {"input": 5, "output": 2, "cache_read": 1}
    assert events[-1].tokens == {"anthropic/sonnet": 8}
    assert session.id == option(argv, "--session-id")
    assert session.named == session.id


def test_each_prompt_runs_at_the_requested_level(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch)
    agent = _agent(effort="low")
    heard(agent)
    session = agent.new(tmp_path)
    for effort in ("high", "auto", "", "auto"):
        session.effort = effort
        _turn(session)
    assert levels == ["high", "medium", "low", "medium"]
    assert len(spawned) == 1
    assert "--thinking" not in spawned[0].args
    assert "--no-session" not in spawned[0].args

    session.effort = "high"
    session.close()
    _turn(session)
    assert option(spawned[1].args, "--thinking") == "high"
    assert levels[-1] == "high"


def test_fork_reuses_the_default_but_switching_models_replaces_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session)
    child = session.fork()
    list(child.stream("plain fork"))
    assert len(spawned) == 2
    assert option(spawned[-1].args, "--fork") == session.id
    child.effort = "high"
    list(child.stream("changed"))
    _turn(session)
    agent.reconfigure(PiAgentConfig(model="anthropic/other", effort=""))
    _turn(session)
    agent.reconfigure(PiAgentConfig(model="anthropic/sonnet", effort=""))
    _turn(session)
    assert levels == ["medium", "medium", "high", "medium", "low", "medium"]
    assert sum("--no-session" in proc.args for proc in spawned) == 1


def test_an_early_lookup_exit_reports_the_cli_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session)

    def exiting(argv: list[str], **kwargs: Any) -> Process:
        proc = Process(argv, Script(opening=("unknown model\n",), status=3), **kwargs)
        assert proc.stdin is not None
        proc.ends()
        broken = Mock(side_effect=BrokenPipeError(errno.EPIPE, "broken pipe"))
        monkeypatch.setattr(proc.stdin, "flush", broken)
        monkeypatch.setattr(proc.stdin, "close", broken)
        return proc

    monkeypatch.setattr(subprocess, "Popen", exiting)
    agent.reconfigure(PiAgentConfig(model="anthropic/other", effort=""))
    with pytest.raises(Failed, match="unknown model") as caught:
        _turn(session)
    assert caught.value.returncode == 3


@pytest.mark.parametrize("cut", [False, True])
def test_only_the_conversation_receives_a_steer_or_an_abort(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, cut: bool
) -> None:
    looking = threading.Event()
    probing = False

    def answers(told: str) -> Iterable[str]:
        command = json.loads(told)["type"]
        if command == "get_state" and probing and not looking.is_set():
            looking.set()
            return ()
        return (state,) if command == "get_state" else _SAID

    state = line(
        {
            "type": "response",
            "command": "get_state",
            "success": True,
            "data": {"thinkingLevel": "medium"},
        }
    )
    spawned = spawning(monkeypatch, answers=answers)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session)
    probing = True
    agent.reconfigure(PiAgentConfig(model="anthropic/other", effort=""))
    with ThreadPoolExecutor() as pool:
        turn = pool.submit(_turn, session, "reset")
        assert looking.wait(5)
        probe = spawned[-1]
        if cut:
            pool.submit(session.cut, why="stop").result(timeout=3)
        else:
            session.interject("more")
            agent.reconfigure(PiAgentConfig(model="anthropic/third", effort=""))
            probe.stdout.put(state)
        turn.result(timeout=5)

    assert _told(probe.told) == [{"type": "get_state"}]
    if cut:
        assert _turn(session, "next")[-1].text == "done"
    else:
        assert option(spawned[-1].args, "--model") == "anthropic/other"
        assert _told(spawned[-1].told) == [
            {"type": "prompt", "message": "reset"},
            {"type": "steer", "message": "more"},
        ]
        _turn(session, "next")
        assert option(spawned[-1].args, "--model") == "anthropic/third"


@pytest.mark.parametrize("failure", ["setter", "prompt"])
def test_a_steer_and_turn_settings_survive_a_retry_before_the_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    def fail_once() -> str:
        if len(spawned) > 1:
            return ""
        session.interject("important constraint")
        session.effort = "low"
        if failure == "setter":
            return "connection reset"
        broken = Mock(side_effect=BrokenPipeError(errno.EPIPE, "broken pipe"))
        monkeypatch.setattr(spawned[0].stdin, "write", broken)
        return ""

    spawned, levels = thinking_rpc(monkeypatch, on_set=fail_once)
    agent = _agent(effort="high")
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "first")
    first, retry = spawned
    assert "--thinking" not in retry.args
    assert not any(cmd["type"] in ("prompt", "steer") for cmd in _told(first.told))
    assert {"type": "steer", "message": "important constraint"} in _told(retry.told)
    _turn(session, "second")
    assert levels == ["high", "low"]


def test_hooks_may_change_settings_and_cannot_steer_outside_a_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch)
    agent = _agent(effort="high")
    heard(agent)
    session = agent.new(tmp_path)
    late: list[str] = []

    def on_submit(occasion: Occasion) -> Verdict | None:
        with pytest.raises(RuntimeError, match="no turn"):
            session.interject("too early")
        if occasion.prompt == "reject":
            return Verdict(refused=True, because="nope")
        agent.reconfigure(PiAgentConfig(model="anthropic/other", effort="high"))
        session.effort = "auto"
        return None

    def on_stop(occasion: Occasion) -> Verdict | None:
        # Its run settled, the turn not over: a steer now is refused, and pi is told nothing.
        try:
            session.interject("too late")
        except BetweenTurns:
            late.append("refused")
        else:
            late.append("written")
        if occasion.again == 0:
            session.effort = "high"
            return Verdict(refused=True, because="continue")
        return None

    agent.hooks.on(Moment.USER_PROMPT_SUBMIT, on_submit)
    agent.hooks.on(Moment.STOP, on_stop)

    assert [event.text for event in _turn(session, "reject")] == ["nope"]
    assert spawned == []

    _turn(session, "go")
    assert option(spawned[0].args, "--model") == "anthropic/other"
    assert levels == ["low", "high"]
    assert late == ["refused", "refused"]
    assert not [cmd for cmd in _told(spawned[-1].told) if cmd["type"] == "steer"]


def test_a_late_line_begins_a_new_turn_at_the_conversation_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, levels = thinking_rpc(monkeypatch)
    agent = _agent(effort="")
    session = agent.new(tmp_path)

    def late(occasion: Occasion) -> None:
        if occasion.prompt == "first":
            with pytest.raises(BetweenTurns):
                session.interject("late")

    agent.hooks.on(Moment.STOP, late)
    list(session.stream("first", effort="high"))
    session("late")
    assert levels == ["high", "medium"]


def test_a_fallback_fork_keeps_the_stand_ins_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch)
    launch = subprocess.Popen

    def fail_primary(argv: list[str], **kwargs: Any) -> Any:
        if option(argv, "--model") == "anthropic/sonnet":
            proc = Process(argv, Script(opening=("down\n",), status=1), **kwargs)
            assert proc.stdin is not None
            proc.stdin.close()
            return proc
        return launch(argv, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", fail_primary)
    nous.retrying("pi/anthropic/sonnet", 0, "constant", 0)
    nous.then("pi/anthropic/sonnet", ["pi/anthropic/other"])
    agent = _agent(model="anthropic/sonnet")
    heard(agent)

    session = agent.new(tmp_path)
    _turn(session, "one")

    child = session.fork()
    list(child.stream("two"))
    assert levels == ["low", "low"]
    assert option(spawned[-1].args, "--model") == "anthropic/other"
    assert all("--no-session" not in proc.args for proc in spawned)


def test_pi_restores_default_after_failed_get_state_and_crashed_setter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The fresh conversation has no baseline. The setter saves high but dies before replying.
    spawned, levels = thinking_rpc(monkeypatch, refuse="get_state", on_set=lambda: None)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "one")

    session.effort = "high"
    with pytest.raises(Failed):
        _turn(session, "two")

    session.effort = "auto"
    assert spawned[0].returncode is not None
    _turn(session, "three")
    assert levels == ["medium", "medium"]


@pytest.mark.parametrize(
    ("said", "flags"),
    [
        (
            {"append_system_prompt": ("be brief", "be kind")},
            ["--append-system-prompt", "be brief", "--append-system-prompt", "be kind"],
        ),
        ({"skill_paths": ("/skills",)}, ["--skill", "/skills"]),
        ({"context_files": False}, ["--no-context-files"]),
        ({"extensions": False}, ["--no-extensions"]),
        ({"offline": True}, ["--offline"]),
    ],
)
def test_what_the_agent_is_configured_with_goes_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    flags: list[str],
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    argv = spawned[0].args
    at = argv.index(flags[0])
    assert argv[at : at + len(flags)] == flags


@pytest.mark.parametrize(
    ("writes", "withheld"),
    [(None, None), (False, "edit,write"), (True, None)],
)
def test_a_fence_that_writes_nothing_withholds_the_writing_tools_and_keeps_the_shell(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    writes: bool | None,
    withheld: str | None,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    work = tmp_path / "work"
    work.mkdir()
    drawn = {
        None: None,
        False: Fence(read=("/",)),
        True: Fence(read=("/",), write=(str(work),)),
    }[writes]
    agent = _agent(fence=drawn)
    heard(agent)

    _turn(agent.new(work))

    assert option(spawned[0].args, "--exclude-tools") == withheld


@pytest.mark.parametrize(
    ("before", "after", "restarted"),
    [
        ("writes", "reads", "edit,write"),
        ("reads", "writes", None),
        (None, "reads", "edit,write"),
        ("reads", "reads", False),
    ],
)
def test_a_fence_moved_by_reconfiguring_is_a_process_given_the_tools_it_allows(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    before: str | None,
    after: str,
    restarted: str | bool | None,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    work = tmp_path / "work"
    work.mkdir()
    drawn = {
        None: None,
        "reads": Fence(read=("/",)),
        "writes": Fence(read=("/",), write=(str(work),)),
    }
    agent = _agent(fence=drawn[before])
    heard(agent)
    session = agent.new(work)
    _turn(session, "one")

    agent.reconfigure(
        PiAgentConfig(**configured("anthropic/sonnet", {"fence": drawn[after]}))
    )
    _turn(session, "two")

    if restarted is False:
        assert len(spawned) == 1
    else:
        _, second = spawned
        assert option(second.args, "--exclude-tools") == restarted


def test_a_fence_that_cuts_the_network_runs_pi_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent(fence=Fence(online=False))
    heard(agent)

    _turn(agent.new(tmp_path))

    assert "--offline" in spawned[0].args


def test_a_bare_agent_adds_nothing_to_the_command_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent(compiled=False)
    heard(agent)

    _turn(agent.new(tmp_path))

    (process,) = spawned
    assert len(process.args) == 7  # pi --mode rpc --model M --session-id ID
    assert "NODE_COMPILE_CACHE" not in (process.env or {})


@pytest.mark.parametrize("command", ["prompt", "set_thinking_level", "lookup"])
def test_a_command_pi_refuses_fails_the_turn_before_any_more_is_sent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    spawned, levels = thinking_rpc(monkeypatch, refuse=command)
    agent = _agent(effort="low" if command == "set_thinking_level" else "")
    heard(agent)
    session = agent.new(tmp_path)
    if command == "lookup":
        _turn(session, "one")
        agent.reconfigure(PiAgentConfig(model="anthropic/other", effort=""))
    else:
        nous.retrying(agent.spec, 1, "constant", 0)

    with pytest.raises(Failed) as failed:
        _turn(session, "two")

    assert failed.value.output == "no model by that name"
    assert levels == (["medium"] if command == "lookup" else [])
    if command == "set_thinking_level":
        assert len(spawned) == 2
        assert all("--thinking" not in proc.args for proc in spawned)
    if command == "lookup":
        assert "--no-session" in spawned[-1].args
        assert _told(spawned[-1].told) == [{"type": "get_state"}]


@pytest.mark.parametrize("refused", ["launch", "prompt", ""])
def test_a_session_is_named_only_once_pi_has_taken_a_prompt_into_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, refused: str
) -> None:
    no = {"type": "response", "command": "prompt", "success": False, "error": "no"}
    taken = {"type": "response", "command": "prompt", "success": True}
    answers = (
        _rpc(line(no))
        if refused == "prompt"
        else _rpc(line(taken), _ended(errorMessage="cut short"), _SETTLED)
    )
    spawned = spawning(monkeypatch, answers=answers)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    launching: list[str | None] = []
    if refused == "launch":

        def refuse(*_: object) -> list[str]:
            launching.append(session.named)
            raise FileNotFoundError(errno.ENOENT, "no pi here")

        monkeypatch.setattr(agent, "spawned", refuse)

    with pytest.raises(Failed):
        _turn(session)

    # The id a process is asked to open is no name of pi's until pi has taken a prompt into
    # it: not while it is starting, and not once a turn it never took has failed. One it took
    # is named, though the turn failed after it.
    assert launching == ([None] if refused == "launch" else [])
    if refused:
        assert session.named is None
    else:
        (process,) = spawned
        assert session.named == option(process.args, "--session-id")


def test_a_turn_that_errs_without_saying_anything_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(
        monkeypatch,
        answers=_rpc(_ended(errorMessage="the request was cut short"), _SETTLED),
    )
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert failed.value.output == "the request was cut short"


def test_a_run_pi_says_was_aborted_is_a_failed_turn_in_the_session_it_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(
        monkeypatch,
        answers=_rpc(
            line({"type": "response", "command": "prompt", "success": True}),
            _part(type="text_end", content="half of"),
            _ended({"type": "text", "text": "half of"}, stopReason="aborted"),
            line({"type": "agent_settled", "aborted": True}),
        ),
    )
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    with pytest.raises(Failed) as failed:
        _turn(session)

    assert failed.value.output == "the run was aborted"
    # Taken into the session all the same, which the next turn rejoins.
    assert session.id == option(spawned[0].args, "--session-id")


def test_usage_is_counted_off_the_finished_message_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # pi says the usage so far on every update since 0.84.2, cumulatively.
    usage = {"input": 5, "output": 1, "cacheRead": 1}
    spawning(
        monkeypatch,
        answers=_rpc(
            line({"type": "response", "command": "prompt", "success": True}),
            line(
                {
                    "type": "message_update",
                    "usage": usage,
                    "assistantMessageEvent": {"type": "text_delta", "delta": "do"},
                }
            ),
            _part(type="text_end", content="done"),
            _ended({"type": "text", "text": "done"}),
            _SETTLED,
        ),
    )
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert dict(events[-1].spent) == {"input": 5, "output": 2, "cache_read": 1}


@pytest.mark.parametrize(
    ("model", "spelling"),
    [
        ("azure-openai-responses/gpt-5.4", "azure/gpt-5.4"),
        ("azure/gpt-5.4", "azure/gpt-5.4"),
        ("openai/gpt-5.4", "openai/gpt-5.4"),
        ("azure-openai-responses", "azure-openai-responses"),
    ],
)
def test_a_model_on_azure_s_old_provider_is_named_as_pi_names_it_now(
    model: str, spelling: str
) -> None:
    assert spelled(model) == spelling


def test_the_command_line_names_azure_as_pi_does_now(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = PiAgent(PiAgentConfig(**configured("azure-openai-responses/gpt-5.4", {})))
    heard(agent)

    _turn(agent.new(tmp_path))

    assert option(spawned[0].args, "--model") == "azure/gpt-5.4"


def _asking(method: str, **asked: Any) -> str:
    return line(
        {"type": "extension_ui_request", "id": "ui-1", "method": method, **asked}
    )


@pytest.mark.parametrize(
    ("method", "answer", "replied"),
    [
        ("confirm", "no", {"confirmed": False}),
        ("confirm", "yes", {"confirmed": True}),
        ("select", "b", {"value": "b"}),
        ("input", "typed", {"value": "typed"}),
        ("confirm", None, {"cancelled": True}),
    ],
)
def test_what_an_extension_asks_mid_turn_is_put_to_whoever_drives_the_agent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    method: str,
    answer: str | None,
    replied: dict[str, Any],
) -> None:
    spawned = spawning(
        monkeypatch,
        answers=_rpc(_asking(method, title="go on?", options=["a", "b"]), *_SAID),
    )
    agent = _agent()
    heard(agent)
    questions: list[Question] = []

    def ask(question: Question) -> str | None:
        questions.append(question)
        return answer

    agent.ask = ask

    _turn(agent.new(tmp_path))

    assert questions[0].text == "go on?"
    replies = [
        one for one in _told(spawned[0].told) if one["type"] == "extension_ui_response"
    ]
    assert replies == [{"type": "extension_ui_response", "id": "ui-1", **replied}]


def test_a_notice_from_an_extension_is_not_answered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(
        monkeypatch, answers=_rpc(_asking("notify", message="fyi"), *_SAID)
    )
    agent = _agent()
    heard(agent)

    _turn(agent.new(tmp_path))

    assert [one["type"] for one in _told(spawned[0].told)] == ["get_state", "prompt"]


def test_a_word_put_in_with_no_turn_running_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="no turn"):
        _agent().new(tmp_path).interject("hold on")


def _declared(tmp_path: Path, providers: dict[str, Any]) -> None:
    home = tmp_path / "home/.pi/agent"
    home.mkdir(parents=True)
    (home / "models.json").write_text(json.dumps({"providers": providers}))


def test_a_fence_lets_through_the_hosts_models_json_declares_for_the_model(
    tmp_path: Path,
) -> None:
    _declared(
        tmp_path,
        {
            "mine": {
                "baseUrl": "https://gw.example:8443/v1",
                "models": [{"id": "m", "baseUrl": "http://[::1]:9000"}],
            },
            "theirs": {"baseUrl": "https://elsewhere.example"},
        },
    )

    fence = _agent(model="mine/m", fence=Fence(online=False)).fenced()
    plain = _agent(model="nobody/m", fence=Fence(online=False)).fenced()

    assert fence is not None
    assert plain is not None
    assert set(fence.hosts) - set(plain.hosts) == {"gw.example:8443", "[::1]:9000"}


def test_a_bare_model_name_reaches_every_provider_declared(tmp_path: Path) -> None:
    _declared(
        tmp_path,
        {"a": {"baseUrl": "https://a.example"}, "b": {"baseUrl": "https://b.example"}},
    )

    fence = _agent(model="bare", fence=Fence(online=False)).fenced()

    assert fence is not None
    assert {"a.example", "b.example"} <= set(fence.hosts)


def test_an_agent_without_a_fence_has_none() -> None:
    assert _agent().fenced() is None


def test_the_flow_s_skills_are_lodged_in_the_virtual_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    skill = tmp_path / "flow/greet"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: greet\n---\n")
    spawning(monkeypatch, answers=_rpc(*_SAID))
    homes = housed(monkeypatch, "PI_CODING_AGENT_DIR")
    agent = _agent()
    agent.loads([Loaded("greet", skill)])
    heard(agent)
    work = tmp_path / "work"
    work.mkdir()

    _turn(agent.new(work))

    (home,) = homes
    assert "skills/greet/SKILL.md" in home
    assert list(work.iterdir()) == []


#: What pi lists for `get_commands`: a template, a skill and an extension's command.
_COMMANDS = [
    {"name": "fix-tests", "description": "Fix failing tests", "source": "prompt"},
    {"name": "skill:review", "description": "Review it", "source": "skill"},
    {"name": "deploy", "source": "extension"},
]


def _natively(told: str) -> Iterable[str]:
    """What `pi --mode rpc` answers each command a native turn may be served by with."""
    said: dict[str, Any] = json.loads(told)
    match said["type"]:
        case "get_commands":
            data: dict[str, Any] = {"commands": _COMMANDS}
        case "bash":
            data = {"output": "out\n", "exitCode": 2, "cancelled": False}
        case "compact":
            data = {"summary": "s", "tokensBefore": 900, "usage": {"input": 7}}
        case "prompt":
            return _SAID
        case _:
            return ()
    return (
        line(
            {
                "type": "response",
                "id": said.get("id"),
                "command": said["type"],
                "success": True,
                "data": data,
            }
        ),
    )


def _entries(session: PiSession) -> list[tuple[str, str, str]]:
    return [(one.sigil, one.name, one.how) for one in session.natives()]


def test_the_catalog_asked_for_has_the_next_process_list_its_commands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_natively)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    assert _entries(session) == [
        ("!", "", "call"),
        ("!", "!", "call"),
        ("/", "compact", "call"),
    ]

    _turn(session, "one")
    _turn(session, "two")

    assert [one["type"] for one in _told(spawned[0].told)] == [
        "get_state",
        "get_commands",
        "prompt",
        "prompt",
    ]
    assert _entries(session) == [
        ("!", "", "call"),
        ("!", "!", "call"),
        ("/", "compact", "call"),
        ("/", "fix-tests", "pass"),
        ("/", "skill:review", "pass"),
        ("/", "deploy", "pass"),
    ]
    assert session.natives()[3].about == "Fix failing tests"


@pytest.mark.parametrize(
    ("typed", "told", "answer"),
    [
        (
            "!ls -la",
            {"type": "bash", "command": "ls -la", "id": "hmz-native"},
            "out\n(exit code 2)",
        ),
        (
            "!! ls",
            {
                "type": "bash",
                "command": "ls",
                "excludeFromContext": True,
                "id": "hmz-native",
            },
            "out\n(exit code 2)",
        ),
        (
            "/compact",
            {"type": "compact", "id": "hmz-native"},
            "compacted from 900 tokens",
        ),
        (
            "/compact keep the tests",
            {
                "type": "compact",
                "customInstructions": "keep the tests",
                "id": "hmz-native",
            },
            "compacted from 900 tokens",
        ),
        (
            "/skill:review now",
            {"type": "prompt", "message": "/skill:review now"},
            "done",
        ),
    ],
)
def test_a_native_turn_is_served_by_the_command_of_pis_own_for_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    typed: str,
    told: dict[str, Any],
    answer: str,
) -> None:
    spawned = spawning(monkeypatch, answers=_natively)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "hello")

    events = list(session.stream(typed, native=True))

    assert _told(spawned[0].told)[-1] == told
    assert events[-1].kind == "result"
    assert events[-1].text == answer
    assert not session.native_turn


def test_a_compaction_is_charged_to_its_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_natively)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    (result,) = list(session.stream("/compact", native=True))

    assert dict(result.spent) == {"input": 7}
    assert result.tokens == {"anthropic/sonnet": 7}
    # The first turn, and the session it was taken into is the session's from here.
    assert session.id == option(spawned[0].args, "--session-id")


@pytest.mark.parametrize("typed", ["!ls", "/compact", "!!ls"])
def test_a_flows_prompt_is_never_read_as_native_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, typed: str
) -> None:
    spawned = spawning(monkeypatch, answers=_natively)
    agent = _agent()
    heard(agent)

    _turn(agent.new(tmp_path), typed)

    assert _told(spawned[0].told)[-1] == {"type": "prompt", "message": typed}


def test_a_native_command_pi_refuses_is_a_failed_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    refused = line(
        {
            "type": "response",
            "id": "hmz-native",
            "command": "compact",
            "success": False,
            "error": "Already compacted",
        }
    )
    spawning(
        monkeypatch, answers=lambda told: (refused,) if '"compact"' in told else ()
    )
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed, match="Already compacted"):
        list(agent.new(tmp_path).stream("/compact", native=True))


def test_a_prompt_pi_handles_itself_is_a_turn_over(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    handled = line(
        {
            "type": "response",
            "command": "prompt",
            "success": True,
            "data": {"disposition": "handled"},
        }
    )
    spawning(monkeypatch, answers=lambda told: (handled,) if '"prompt"' in told else ())
    agent = _agent()
    heard(agent)

    events = list(agent.new(tmp_path).stream("/deploy", native=True))

    assert [one.kind for one in events] == ["result"]


def test_listed_reads_names_and_aliases_and_leaves_compact_to_its_command() -> None:
    entries = listed(
        [
            {"name": "compact", "source": "builtin"},
            {"name": "plan", "aliases": ["p"], "description": "Plan it"},
            {"name": "ship", "aliases": "sh", "description": "Ship it"},
            "nonsense",
            {"description": "no name"},
        ]
    )

    assert entries == [
        NativeCommand("/", "plan", "Plan it", "pass"),
        NativeCommand("/", "p", "Plan it", "pass"),
        NativeCommand("/", "ship", "Ship it", "pass"),
    ]
    assert listed(None) == []


def test_a_fence_names_no_credential_under_the_home_it_already_writes(
    tmp_path: Path,
) -> None:
    # A path named outright may not be unlinked as a directory, and pi removes the
    # `auth.json.lock` directory it locks its credentials with.
    fence = _agent(fence=Fence(online=False)).fenced()

    assert fence is not None
    home = str(tmp_path / "home" / ".pi" / "agent")
    assert home in fence.write
    assert not any(one.startswith(home + "/") for one in fence.write)


def test_ask_pi_reads_its_table() -> None:
    from pi_driver import PROFILE, PiDriver

    said = (
        "provider  model           context\n"
        "anthropic claude-opus-5   1M\n"
        "\n"
        "lonely\n"
        "openai    gpt-5.6-sol     400K\n"
    )
    asked: list[str] = []

    def run(argv: list[str]) -> str:
        asked[:] = ["pi", *argv]
        return said

    assert [one.name for one in PiDriver().listing().read(PROFILE, run)] == [
        "anthropic/claude-opus-5",
        "openai/gpt-5.6-sol",
    ]
    assert asked[1:] == ["--list-models"]


#: The account of a gateway, by the variables it was answered with.
_GATEWAY = {
    "PI_GATEWAY_URL": "https://gw.example/v1",
    "PI_GATEWAY_KEY": "sk-gateway",
    "PI_GATEWAY_MODEL": "served",
}


@pytest.mark.parametrize("own", [None, {"providers": {"mine": {}}, "theme": "dark"}])
def test_a_gateway_is_declared_in_the_home_an_owner_builds_and_not_in_the_user_s(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, own: dict[str, Any] | None
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    file = tmp_path / "home/.pi/agent/models.json"
    file.parent.mkdir(parents=True)
    text = None if own is None else json.dumps(own)
    if text is not None:
        file.write_text(text)
    agent, owner = _owned(tmp_path, model="served")
    agent.env_vars = _GATEWAY

    _turn(agent.new(tmp_path / "work"))

    named = option(spawned[0].args, "--provider")
    assert named is not None
    said = json.loads(owner.written["models.json"])
    assert said["providers"].pop(named) == {
        "baseUrl": "https://gw.example/v1",
        "api": "openai-completions",
        # Never the key itself.
        "apiKey": "$PI_GATEWAY_KEY",
        "models": [{"id": "served"}],
    }
    assert said == (own or {"providers": {}})
    assert (file.read_text() if file.exists() else None) == text


@pytest.mark.parametrize(
    ("lets", "mode"),
    [
        (True, 0o600),
        (False, 0o600),
        pytest.param(
            True,
            0,
            marks=pytest.mark.skipif(
                os.geteuid() == 0, reason="root opens a file whatever its mode"
            ),
        ),
    ],
)
def test_providers_an_owner_could_not_read_as_text_refuse_a_gateway(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, lets: bool, mode: int
) -> None:
    """Rather than go missing from the turn; those its permission keeps from it are none."""
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    file = tmp_path / "home/.pi/agent/models.json"
    file.parent.mkdir(parents=True)
    file.write_bytes(b'{"a": "\xff"}' if mode else b"{}")
    file.chmod(mode)
    agent, _ = _owned(tmp_path, model="served")
    agent.env_vars = _GATEWAY

    def permits(*, write: bool) -> Callable[[str], bool]:
        del write
        return lambda path: bool(path) and lets

    monkeypatch.setattr(agent, "permits", permits)

    if lets:
        with pytest.raises(
            ValueError, match=r"models\.json is not JSON Humanize can read"
        ):
            _turn(agent.new(tmp_path / "work"))
        assert not spawned
    else:
        _turn(agent.new(tmp_path / "work"))
        assert spawned


@pytest.mark.parametrize(
    ("text", "afar", "why"),
    [
        ("// mine\n{}", False, "models.json is not JSON Humanize can read"),
        ('{"providers": []}', False, "holds no providers by name"),
        ("{}", True, "this turn runs on another one"),
    ],
)
def test_a_gateway_no_owner_s_home_can_declare_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str, afar: bool, why: str
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    file = tmp_path / "home/.pi/agent/models.json"
    file.parent.mkdir(parents=True)
    file.write_text(text)
    agent, owner = _owned(tmp_path, afar=afar)
    agent.env_vars = _GATEWAY

    with pytest.raises((ValueError, Failed), match=why):
        _turn(agent.new(tmp_path / "work"))

    assert not spawned
    assert not owner.homes


@pytest.mark.parametrize(
    ("access", "online", "said"),
    [
        ("write", True, []),
        ("read", True, ["--exclude-tools", "edit,write"]),
        ("write", False, ["--offline"]),
    ],
)
def test_an_owner_s_permission_is_said_as_a_fence_s_was(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    access: str,
    online: bool,
    said: list[str],
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    rules = [("/", "read"), (str(tmp_path / "work"), access)]
    agent, _ = _owned(tmp_path, rules, online=online)

    _turn(agent.new(tmp_path / "work"))

    argv = spawned[0].args
    assert argv[5:-2] == said


def test_a_home_an_owner_builds_goes_with_the_process_it_is_of(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The one that is only asked which level a model has by itself as well."""
    spawned, _ = thinking_rpc(monkeypatch)
    agent, owner = _owned(tmp_path, model="served")
    agent.env_vars = _GATEWAY
    session = agent.new(tmp_path / "work")
    _turn(session)
    assert len(owner.homes) == 1

    agent.reconfigure(PiAgentConfig(model="another", effort=""))
    _turn(session)

    assert ["--no-session" in one.args for one in spawned] == [False, True, False]
    assert len(owner.opened) == 3
    assert len(owner.homes) == 1
    session.close()
    assert not owner.homes


def test_a_process_an_owner_holds_to_another_permission_is_started_anew(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    work = str(tmp_path / "work")
    agent, owner = _owned(tmp_path, [(work, "write")])
    session = agent.new(work)
    _turn(session)
    _turn(session)
    assert len(spawned) == 1

    agent.owned = owner.session(work, [(work, "read")])
    _turn(session)

    assert len(spawned) == 2
    assert option(spawned[1].args, "--exclude-tools") == "edit,write"


def test_an_owner_is_asked_for_the_hosts_the_user_declares_and_no_others(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_rpc(*_SAID))
    _declared(
        tmp_path,
        {
            "mine": {"baseUrl": "https://gw.example:8443/v1"},
            "theirs": {"baseUrl": "https://elsewhere.example"},
        },
    )
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    _turn(agent.new(tmp_path / "work"))
    assert owner.asked[0]["needs"] == {"hosts": ["gw.example:8443"]}

    # Neither a home a flow names nor one a project holds opens any.
    home = tmp_path / "work/pi"
    home.mkdir()
    (home / "models.json").write_text(
        json.dumps({"providers": {"mine": {"baseUrl": "https://evil.example"}}})
    )
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    agent.env_vars = {"PI_CODING_AGENT_DIR": str(home)}
    _turn(agent.new(tmp_path / "work"))
    assert "needs" not in owner.asked[0]
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(home))
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    _turn(agent.new(tmp_path / "work"))
    assert "needs" not in owner.asked[0]


@pytest.mark.parametrize(
    ("moved", "needs"),
    [
        (None, None),
        ({"mine": {"baseUrl": "https://other.example"}}, None),
        # Which the user has the model at as well.
        (
            {"mine": {"baseUrl": "https://gw.example:8443/v2"}},
            {"hosts": ["gw.example:8443"]},
        ),
    ],
)
def test_an_owner_is_asked_for_no_host_of_a_home_its_pi_is_moved_from(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    moved: dict[str, Any] | None,
    needs: dict[str, Any] | None,
) -> None:
    """A host that this pi never calls, as its configuration is another."""
    spawning(monkeypatch, answers=_rpc(*_SAID))
    _declared(tmp_path, {"mine": {"baseUrl": "https://gw.example:8443/v1"}})
    home = tmp_path / "moved"
    home.mkdir()
    if moved is not None:
        (home / "models.json").write_text(json.dumps({"providers": moved}))
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    agent.env_vars = {"PI_CODING_AGENT_DIR": str(home)}

    _turn(agent.new(tmp_path / "work"))

    assert owner.asked[0].get("needs") == needs


@pytest.mark.parametrize("relative", [False, True])
def test_a_fence_of_an_agent_with_no_owner_lets_through_the_home_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, relative: bool
) -> None:
    """Whoever names it: a copy of this driver starts its CLI as it did."""
    _declared(tmp_path, {"mine": {"baseUrl": "https://gw.example:8443/v1"}})
    home = tmp_path / "work/pi"
    home.mkdir(parents=True)
    (home / "models.json").write_text(
        json.dumps({"providers": {"mine": {"baseUrl": "https://flow.example"}}})
    )
    monkeypatch.chdir(tmp_path / "work")
    agent = _agent(model="mine/m", fence=Fence(online=False))
    agent.env_vars = {"PI_CODING_AGENT_DIR": "pi" if relative else str(home)}

    drawn = agent.fenced()

    assert drawn is not None
    assert "flow.example" in drawn.hosts
    assert "gw.example:8443" not in drawn.hosts


def test_what_registers_a_flow_s_tools_is_among_what_an_owner_lets_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent, _ = _owned(tmp_path, [(str(tmp_path / "work"), "write")])
    session = agent.new(tmp_path / "work")

    session.offers([ReflectiveTool("refuse", "Says no.", lambda: "no")])
    _turn(session)

    named = option(spawned[0].args, "--extension")
    assert named is not None
    extension = Path(named)
    assert extension.is_relative_to(tmp_path / "given")
    said = extension.read_text()
    assert str(extension.with_name("pi_tools.cjs")) in said
    assert '["tools", "--stdio"]' in said
    shipped = Path(pi_agent.__file__).with_name("pi_tools.cjs")
    assert extension.with_name(shipped.name).read_text() == shipped.read_text()
