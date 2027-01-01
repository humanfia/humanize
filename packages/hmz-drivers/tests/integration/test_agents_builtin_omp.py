"""`omp_driver`: pi's driver speaking to omp, and where the two part.

What is checked is what differs from pi -- the command line, the framing a process is told
before its first prompt, the turn ending on a terminal `agent_end`, the tool named off what its
start carries, the fence as omp's approval mode, and the providers declared in YAML -- each
through a turn of a scripted process. What omp says to a turn is pi's protocol, which
`test_pi` checks.
"""

from __future__ import annotations

import base64
import json
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml

from hmz.coganchor import fence
from hmz.coganchor.agents import Failed, driver
from hmz.coganchor.fence import Fence
from omp_driver.agent import (
    OhMyPiAgent,
    OhMyPiAgentConfig,
    OhMyPiSession,
)
from tests.support import standing
from tests.support.coganchor.doubles_u4 import fenceable
from tests.support.coganchor.doubles_u5 import (
    configured,
    heard,
    line,
    option,
    spawning,
)
from tests.support.daemon.agents_helpers import thinking_rpc

from ..support import client
from ..support.owner_scripted import Scripted

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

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


_MODEL = "deepseek/deepseek-v4-flash"

#: How every omp here is started, after the command and before anything a config adds.
_BARE = ["--mode", "rpc", "--model", _MODEL]


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own, so that no `models.yml` of whoever runs it is read."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    monkeypatch.delenv("NODE_COMPILE_CACHE", raising=False)


#: What a process is told before its first prompt: protocol v2, and updates as deltas.
_FRAMING = [
    {"type": "negotiate_protocol", "id": "hmz-framing", "protocolVersion": 2},
    {
        "type": "set_event_filter",
        "id": "hmz-framing",
        "events": None,
        "messageUpdates": "delta",
    },
]


def _agent(**said: Any) -> OhMyPiAgent:
    return OhMyPiAgent(OhMyPiAgentConfig(**configured(_MODEL, said)))


def _owned(
    tmp_path: Path,
    rules: Sequence[tuple[str, str]] | None = None,
    *,
    online: bool = True,
    afar: bool = False,
    **said: Any,
) -> tuple[OhMyPiAgent, Scripted]:
    """An agent whose owner starts its CLI and holds it to those rules, and that owner."""
    agent = _agent(**said)
    heard(agent)
    owner = Scripted(tmp_path / uuid.uuid4().hex, tmp_path / "home/.omp/agent")
    given = tmp_path / "given"
    given.mkdir(exist_ok=True)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    agent.owned = owner.session(
        work,
        rules,
        online=online,
        afar=afar,
        where="there" if afar else "here",
        given=str(given),
        unpacked=str(tmp_path / "unpacked"),
    )
    return agent, owner


def _part(**event: Any) -> str:
    return line({"type": "message_update", "assistantMessageEvent": event})


def _ended(text: str) -> str:
    return line(
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": text}],
                "usage": {"input": 5, "output": 2, "cacheRead": 1, "cacheWrite": 3},
                "stopReason": "stop",
            },
        }
    )


def _stopped(**more: Any) -> str:
    return line({"type": "agent_end", "messages": [], **more})


_PROMPTED = line({"type": "response", "command": "prompt", "success": True})

#: What omp says in RPC mode for one prompt that ran one command, where it is too old to take
#: message updates as deltas: the call is named on the message so far, as 18.2.8 names it.
_SAID = (
    _PROMPTED,
    line({"type": "agent_start"}),
    _part(type="thinking_end", contentIndex=0, content="hmm"),
    _part(
        type="toolcall_start",
        contentIndex=1,
        partial={
            "role": "assistant",
            "content": [
                {"type": "thinking", "thinking": "hmm"},
                {"type": "toolCall", "id": "call_1", "name": "bash", "arguments": {}},
            ],
        },
    ),
    _part(type="toolcall_delta", contentIndex=1, delta='{"command": "echo hi"'),
    _part(type="toolcall_delta", contentIndex=1, delta="}"),
    _part(
        type="toolcall_end",
        contentIndex=1,
        toolCall={
            "type": "toolCall",
            "id": "call_1",
            "name": "bash",
            "arguments": {"command": "echo hi"},
        },
    ),
    _part(type="text_end", contentIndex=0, content="done"),
    _ended("done"),
    _stopped(isTerminal=True),
)


def _rpc(
    *said: str, opened: Iterable[str] = ("s-1", "s-2")
) -> Callable[[str], Iterable[str]]:
    """Answers every prompt with `said`, and each `get_state` with the next session opened.

    The framing is refused, as an omp older than it refuses it.
    """
    ids = iter(opened)

    def answers(told: str) -> Iterable[str]:
        asked = json.loads(told)
        if asked["type"] == "get_state":
            data = {"sessionId": next(ids)}
            return (
                line(
                    {
                        "type": "response",
                        "command": "get_state",
                        "id": asked["id"],
                        "success": True,
                        "data": data,
                    }
                ),
            )
        if asked["type"] in ("negotiate_protocol", "set_event_filter"):
            return (
                line(
                    {
                        "type": "response",
                        "command": asked["type"],
                        "id": asked["id"],
                        "success": False,
                        "error": f"Unknown command: {asked['type']}",
                    }
                ),
            )
        return said if asked["type"] == "prompt" else ()

    return answers


def _told(told: list[str]) -> list[dict[str, Any]]:
    return [json.loads(one) for one in told]


def _turn(session: OhMyPiSession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_omp_is_driven_by_its_own_classes() -> None:
    assert driver("omp") == (OhMyPiAgent, OhMyPiAgentConfig)
    agent = _agent()
    assert agent.backend == "omp"
    assert isinstance(agent.new(), OhMyPiSession)
    assert OhMyPiSession.steers


def test_a_fresh_session_asks_omp_which_one_it_opened_and_ends_on_agent_end(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session, "hello")

    (process,) = spawned
    assert Path(process.args[0]).name == "omp"
    assert process.args[1:] == _BARE
    assert "NODE_COMPILE_CACHE" not in (process.env or {})
    assert _told(process.told) == [
        *_FRAMING,
        {"type": "get_state", "id": "hmz-session"},
        {"type": "prompt", "message": "hello"},
    ]
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "bash echo hi"),
        ("text", "done"),
        ("result", "done"),
    ]
    assert dict(events[-1].spent) == {
        "input": 5,
        "output": 2,
        "cache_read": 1,
        "cache_write": 3,
    }
    assert session.id == "s-1"


def test_the_next_process_resumes_the_session_omp_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session, "one")
    session.close()
    _turn(session, "two")

    first, second = spawned
    assert option(first.args, "--resume") is None
    assert second.args[1:] == [*_BARE, "--resume", "s-1"]
    assert _told(second.told) == [*_FRAMING, {"type": "prompt", "message": "two"}]
    assert session.id == "s-1"


def test_fresh_omp_high_then_auto_needs_no_lookup_or_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch, answer=_SAID, default="auto")
    agent = _agent(effort="low")
    heard(agent)
    session = agent.new(tmp_path)
    for effort in ("high", "auto", "", "auto"):
        session.effort = effort
        _turn(session)
    assert levels == ["high", "auto", "low", "auto"]
    assert len(spawned) == 1
    assert "--thinking" not in spawned[0].args
    assert "--no-session" not in spawned[0].args
    agent.reconfigure(OhMyPiAgentConfig(model="anthropic/other", effort="high"))
    _turn(session)
    assert levels[-1] == "low"
    assert option(spawned[-1].args, "--model") == "anthropic/other"


@pytest.mark.parametrize("default", ["auto", ""])
def test_a_fork_inherits_the_default_even_when_the_model_has_no_level(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, default: str
) -> None:
    spawned, levels = thinking_rpc(monkeypatch, answer=_SAID, default=default)
    agent = _agent()
    heard(agent)
    parent = agent.new(tmp_path)
    _turn(parent, "one")

    child = parent.fork()
    list(child.stream("two"))
    assert len(spawned) == 2
    assert option(spawned[1].args, "--fork") == "s-1"
    assert (parent.id, child.id) == ("s-1", "s-2")

    for close in (False, True):
        child.effort = "high"
        list(child.stream("override"))
        if close:
            child.close()
        child.effort = "auto"
        list(child.stream("reset"))
    child.close()
    list(child.stream("resume after reset"))
    _turn(parent, "parent")

    assert levels == [
        default,
        default,
        "high",
        default,
        "high",
        default,
        default,
        default,
    ]
    assert len(spawned) == 4
    assert all("--no-session" not in proc.args for proc in spawned)


def test_a_recalled_fork_restores_an_empty_default_on_auto(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch, answer=_SAID, default="")
    agent = _agent(effort="high")
    heard(agent)
    parent = agent.new(tmp_path)
    _turn(parent, "one")
    sid = parent.id
    parent.close()

    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / f"{sid}.jsonl").write_text("{}\n")
    recalled = agent.recall(sid, kept, tmp_path)
    child = recalled.fork()
    child.effort = "auto"
    list(child.stream("two"))
    assert levels == ["high", ""]
    assert sum("--no-session" in proc.args for proc in spawned) == 1


def test_the_command_line_is_the_model_and_its_effort(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned, levels = thinking_rpc(monkeypatch, answer=_SAID, default="medium")
    agent = _agent(effort="high")
    heard(agent)

    session = agent.new(tmp_path)
    _turn(session)
    assert spawned[0].args[1:] == _BARE

    session.close()
    _turn(session)
    assert option(spawned[1].args, "--resume") == session.id
    assert option(spawned[1].args, "--thinking") == "high"
    assert levels == ["high", "high"]


def test_a_turn_that_keeps_memory_out_is_started_with_an_overlay_saying_it_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent = _agent(memory=False)
    heard(agent)

    _turn(agent.new(tmp_path))

    overlay = option(spawned[0].args, "--config")
    assert overlay is not None
    assert yaml.safe_load(Path(overlay).read_text()) == {"memory": {"backend": "off"}}


@pytest.mark.parametrize("writes", [False, True])
def test_any_fence_runs_omp_asking_nothing_and_none_tells_it_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, writes: bool
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    work = tmp_path / "work"
    work.mkdir()
    drawn = Fence(read=("/",), write=(str(work),) if writes else ())
    agent = _agent(fence=drawn)
    heard(agent)

    _turn(agent.new(work))

    argv = spawned[0].args
    assert spawned[0].launch is not None
    assert argv[1:] == [*_BARE, "--approval-mode", "yolo"]


@pytest.mark.parametrize(
    ("before", "after", "restarted"),
    [
        (None, "reads", ["--approval-mode", "yolo"]),
        ("writes", "reads", ["--approval-mode", "yolo"]),
        ("reads", None, []),
        ("reads", "reads", None),
        (None, None, None),
    ],
)
def test_a_fence_moved_by_reconfiguring_is_a_process_started_inside_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    before: str | None,
    after: str | None,
    restarted: list[str] | None,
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

    agent.reconfigure(OhMyPiAgentConfig(**configured(_MODEL, {"fence": drawn[after]})))
    _turn(session, "two")

    if restarted is None:
        (only,) = spawned
        assert _told(only.told)[-1] == {"type": "prompt", "message": "two"}
    else:
        _, second = spawned
        argv = second.args
        told = argv[argv.index("--") + 2 :] if "--" in argv else argv[1:]
        assert told == [*_BARE, "--resume", "s-1", *restarted]


@pytest.mark.parametrize("unfinished", [{"isTerminal": False}, {"yielded": False}])
def test_an_agent_end_omp_says_is_not_the_last_does_not_end_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unfinished: dict[str, bool]
) -> None:
    spawning(
        monkeypatch,
        answers=_rpc(
            _PROMPTED,
            _ended("retrying"),
            _stopped(**unfinished),
            _ended("the answer"),
            _stopped(isTerminal=True),
        ),
    )
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert [(one.kind, one.text) for one in events] == [("result", "the answer")]


def test_a_tool_call_is_named_off_the_block_its_start_carries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # As 19.4.10 says it once message updates are deltas: no message so far, and the call's
    # id and name on the block, its arguments emptied.
    spawning(
        monkeypatch,
        answers=_rpc(
            _PROMPTED,
            _part(
                type="toolcall_start",
                contentIndex=0,
                block={"type": "toolCall", "id": "c1", "name": "read", "arguments": {}},
            ),
            _part(type="toolcall_delta", contentIndex=0, delta='{"path": "a.txt"}'),
            _ended("done"),
            _stopped(isTerminal=True, yielded=True),
        ),
    )
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert [(one.kind, one.text) for one in events] == [
        ("tool", "read a.txt"),
        ("result", "done"),
    ]


def test_a_run_whose_last_answer_was_aborted_is_a_failed_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    aborted = json.loads(_ended("half of"))
    aborted["message"]["stopReason"] = "aborted"
    spawning(
        monkeypatch,
        answers=_rpc(_PROMPTED, line(aborted), _stopped(isTerminal=True)),
    )
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    with pytest.raises(Failed) as failed:
        _turn(session)

    assert failed.value.output == "the run was aborted"
    assert session.id == "s-1"


def _chunks(frame: dict[str, Any], size: int, named: str = "rpc-1") -> list[str]:
    data = json.dumps(frame).encode()
    pieces = [data[at : at + size] for at in range(0, len(data), size)]
    return [
        line(
            {
                "type": "rpc_chunk",
                "chunkId": named,
                "index": at,
                "count": len(pieces),
                "byteLength": len(data),
                "data": base64.b64encode(piece).decode(),
            }
        )
        for at, piece in enumerate(pieces)
    ]


def test_a_frame_split_into_chunks_is_read_once_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    whole = json.loads(_ended("put back together"))
    # A sequence another starts in the middle of is dropped, and the other read.
    broken = _chunks(json.loads(_ended("dropped")), 40, "rpc-0")[:2]
    spawning(
        monkeypatch,
        answers=_rpc(
            _PROMPTED,
            *broken,
            *_chunks(whole, 40),
            *_chunks(json.loads(_stopped(isTerminal=True)), 7, "rpc-2"),
        ),
    )
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert [(one.kind, one.text) for one in events] == [("result", "put back together")]


def test_a_prompt_omp_answers_itself_ends_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    local = {
        "type": "response",
        "command": "prompt",
        "success": True,
        "data": {"agentInvoked": False},
    }
    spawning(monkeypatch, answers=_rpc(line(local)))
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path), "/session")

    assert [(one.kind, one.text) for one in events] == [("result", "")]


@pytest.mark.parametrize("options", [["Approve", "Deny"], ["a", "b"]])
def test_whatever_omp_asks_goes_to_the_person(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, options: list[str]
) -> None:
    asking = line(
        {
            "type": "extension_ui_request",
            "id": "ui-1",
            "method": "select",
            "title": "Allow tool: write",
            "options": options,
        }
    )
    spawned = spawning(monkeypatch, answers=_rpc(asking, *_SAID))
    agent = _agent()
    heard(agent)
    questions: list[Question] = []

    def ask(question: Question) -> str | None:
        questions.append(question)
        return question.options[0]

    agent.ask = ask

    _turn(agent.new(tmp_path))

    replies = [
        one for one in _told(spawned[0].told) if one["type"] == "extension_ui_response"
    ]
    assert replies == [
        {"type": "extension_ui_response", "id": "ui-1", "value": options[0]}
    ]
    assert [one.options for one in questions] == [tuple(options)]


@pytest.mark.parametrize("named", ["models.yml", "models.yaml"])
def test_a_fence_lets_through_the_hosts_models_yml_declares_for_the_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, named: str
) -> None:
    home = tmp_path / "omp"
    home.mkdir()
    (home / named).write_text(
        "providers:\n"
        "  mine:\n"
        "    baseUrl: https://gw.example:8443/v1\n"
        "    models:\n"
        "      - id: m\n"
        "        baseUrl: http://[::1]:9000\n"
        "  theirs:\n"
        "    baseUrl: https://elsewhere.example\n"
    )
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(home))

    mine = _agent(model="mine/m", fence=Fence(online=False)).fenced()
    plain = _agent(model="nobody/m", fence=Fence(online=False)).fenced()

    assert mine is not None
    assert plain is not None
    assert set(mine.hosts) - set(plain.hosts) == {"gw.example:8443", "[::1]:9000"}


def test_a_fence_that_cuts_the_network_is_not_said_to_omp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    work = tmp_path / "work"
    work.mkdir()
    agent = _agent(fence=Fence(read=("/",), write=(str(work),), online=False))
    heard(agent)

    _turn(agent.new(work))

    argv = spawned[0].args
    # pi's would end `--offline`
    assert spawned[0].launch is not None
    assert argv[1:] == [*_BARE, "--approval-mode", "yolo"]


def test_pis_extension_prefixes_a_flows_tools_as_omp_does() -> None:
    from hmz.harnessdrivers._shared.pi import agent as pi
    from omp_driver import agent as omp

    extension = Path(pi.__file__).with_name("pi_tools.cjs").read_text()

    assert f"name: `{omp.PREFIX}${{tool.name}}`" in extension


#: What omp says of its slash commands as it comes up, unasked.
_COMMANDS = line(
    {
        "type": "available_commands_update",
        "commands": [
            {"name": "compact", "description": "Compact", "source": "builtin"},
            {
                "name": "plan",
                "aliases": ["p"],
                "description": "Plan mode",
                "source": "builtin",
            },
            {"name": "skill:lint", "description": "Lint", "source": "skill"},
        ],
    }
)


def test_the_catalog_is_what_omp_says_it_has_unasked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID), opening=[_COMMANDS])
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)

    assert [(one.sigil, one.name, one.how) for one in session.natives()] == [
        ("!", "", "call"),
        ("!", "!", "call"),
        ("/", "compact", "call"),
        ("/", "plan", "pass"),
        ("/", "p", "pass"),
        ("/", "skill:lint", "pass"),
    ]
    assert "get_commands" not in {one["type"] for one in _told(spawned[0].told)}


def test_a_native_bang_is_omps_own_bash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ran = line(
        {
            "type": "response",
            "id": "hmz-native",
            "command": "bash",
            "success": True,
            "data": {"output": "hi\n", "exitCode": 0},
        }
    )
    answers = _rpc(*_SAID)
    spawned = spawning(
        monkeypatch,
        answers=lambda told: (ran,) if '"bash"' in told else answers(told),
    )
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session)

    events = list(session.stream("!!echo hi", native=True))

    assert _told(spawned[0].told)[-1] == {
        "type": "bash",
        "command": "echo hi",
        "excludeFromContext": True,
        "id": "hmz-native",
    }
    assert [(one.kind, one.text) for one in events] == [("result", "hi")]


def test_ask_omp_reads_the_efforts_each_model_says_it_takes() -> None:
    from omp_driver import PROFILE, OmpDriver

    said = json.dumps(
        {
            "models": [
                {
                    "selector": "deepseek/deepseek-v4-flash",
                    "reasoning": True,
                    "thinking": ["low", "high", "max"],
                },
                {"selector": "groq/llama-x", "reasoning": False, "thinking": None},
                {"id": "unnamed", "reasoning": True, "thinking": ["low"]},
            ]
        }
    )
    asked: list[str] = []

    def run(argv: list[str]) -> str:
        asked[:] = ["omp", *argv]
        return said

    assert [
        (one.name, one.efforts) for one in OmpDriver().listing().read(PROFILE, run)
    ] == [
        ("deepseek/deepseek-v4-flash", ("max", "high", "low", "off")),
        ("groq/llama-x", ()),
    ]
    assert asked[1:] == ["models", "--json"]


@pytest.mark.parametrize("afar", [False, True])
@pytest.mark.parametrize("held", [False, True])
def test_an_owner_s_permission_has_omp_ask_nothing_and_unpack_where_it_may(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, held: bool, afar: bool
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    rules = [(str(tmp_path / "work"), "write")] if held else None
    agent, owner = _owned(tmp_path, rules, afar=afar)

    _turn(agent.new(tmp_path / "work"))

    argv = spawned[0].args
    assert argv[1:] == [*_BARE, "--approval-mode", "yolo"]
    # Where its CLI runs on the machine of its work, it unpacks them there by itself.
    named = str(tmp_path / "unpacked") if held and not afar else None
    assert owner.asked[0].get("env", {}).get("PI_NATIVES_DIR") == named


def test_what_turns_its_memory_off_is_among_what_an_owner_lets_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_rpc(*_SAID))
    agent, _ = _owned(tmp_path, [(str(tmp_path / "work"), "write")], memory=False)

    _turn(agent.new(tmp_path / "work"))

    overlay = option(spawned[0].args, "--config")
    assert overlay is not None
    assert Path(overlay).is_relative_to(tmp_path / "given")
    assert yaml.safe_load(Path(overlay).read_text()) == {"memory": {"backend": "off"}}


@pytest.mark.parametrize("named", ["models.yml", "models.yaml"])
def test_an_owner_is_asked_for_the_hosts_the_user_s_models_yml_declares(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, named: str
) -> None:
    spawning(monkeypatch, answers=_rpc(*_SAID))
    home = tmp_path / "home/.omp/agent"
    home.mkdir(parents=True)
    (home / named).write_text(
        "providers:\n"
        "  mine:\n"
        "    baseUrl: https://gw.example:8443/v1\n"
        "  theirs:\n"
        "    baseUrl: https://elsewhere.example\n"
    )
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    _turn(agent.new(tmp_path / "work"))
    assert owner.asked[0]["needs"] == {"hosts": ["gw.example:8443"]}

    # One a project holds opens none.
    held = tmp_path / "work/omp"
    held.mkdir()
    (held / named).write_text(
        "providers:\n  mine:\n    baseUrl: https://evil.example\n"
    )
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(held))
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    _turn(agent.new(tmp_path / "work"))
    assert "needs" not in owner.asked[0]


def test_an_owner_is_asked_for_no_host_of_a_home_its_omp_is_moved_from(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_rpc(*_SAID))
    home = tmp_path / "home/.omp/agent"
    home.mkdir(parents=True)
    said = "providers:\n  mine:\n    baseUrl: https://gw.example\n"
    (home / "models.yml").write_text(said)
    agent, owner = _owned(tmp_path, [], online=False, model="mine/m")
    agent.env_vars = {"PI_CODING_AGENT_DIR": str(tmp_path / "moved")}

    _turn(agent.new(tmp_path / "work"))

    assert "needs" not in owner.asked[0]


def test_a_fence_of_an_agent_with_no_owner_lets_through_what_a_flow_sets(
    tmp_path: Path,
) -> None:
    """The engine draws that fence, and starts the CLI, itself."""
    home = tmp_path / "work/omp"
    home.mkdir(parents=True)
    said = "providers:\n  mine:\n    baseUrl: https://flow.example\n"
    (home / "models.yml").write_text(said)
    agent = _agent(model="mine/m", fence=Fence(online=False))
    agent.env_vars = {
        "PI_CODING_AGENT_DIR": str(home),
        "CLAUDE_CODE_USE_FOUNDRY": "1",
        "ANTHROPIC_FOUNDRY_RESOURCE": "a-resource",
    }

    drawn = agent.fenced()

    assert drawn is not None
    assert {"flow.example", "a-resource.services.ai.azure.com"} <= set(drawn.hosts)


def test_an_owner_is_asked_for_the_cloud_the_user_is_switched_onto_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_rpc(*_SAID))
    switched = {
        "CLAUDE_CODE_USE_FOUNDRY": "1",
        "ANTHROPIC_FOUNDRY_RESOURCE": "a-resource",
    }
    # A flow's own variables open no host.
    agent, owner = _owned(tmp_path, [], online=False)
    agent.env_vars = switched
    _turn(agent.new(tmp_path / "work"))
    assert "needs" not in owner.asked[0]

    for name, value in switched.items():
        monkeypatch.setenv(name, value)
    agent, owner = _owned(tmp_path, [], online=False)
    _turn(agent.new(tmp_path / "work"))
    assert owner.asked[0]["needs"] == {"hosts": ["a-resource.services.ai.azure.com"]}
    # Nor is the user's let through to an omp that a flow has call another.
    spawning(monkeypatch, answers=_rpc(*_SAID))
    agent, owner = _owned(tmp_path, [], online=False)
    agent.env_vars = {"ANTHROPIC_FOUNDRY_RESOURCE": "another"}
    _turn(agent.new(tmp_path / "work"))
    assert "needs" not in owner.asked[0]
