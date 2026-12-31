"""MiniMax Code: the `mcode exec` a turn is, the efforts it refuses, and the stream read back."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from hmz.coganchor import backends, fence, homes, models
from hmz.coganchor.agents import (
    Failed,
    ReflectiveTool,
    Unfenced,
    Unrecoverable,
    Unserved,
)
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.model.accounts import Model
from hmz.drivers.harnessdriving import fencing
from hmz.drivers.harnessdriving.params import Permission
from hmz.harnessdrivers.builtin.mcode.mcode_agent import (
    MiniMaxCodeAgent,
    MiniMaxCodeAgentConfig,
    MiniMaxCodeSession,
    taken,
)
from tests.support import standing
from tests.support.coganchor.doubles_u4 import Spawner, fenceable, offering

from ..support import client


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


_MODEL = "minimax/MiniMax-M3"


#: What every agent here is made with unless a test says otherwise.
_DEFAULTS: dict[str, Any] = {"model": _MODEL, "effort": ""}


@pytest.fixture
def spawner(monkeypatch: pytest.MonkeyPatch) -> Spawner:
    """Every process a turn asks for, scripted rather than started."""
    return Spawner(monkeypatch)


@pytest.fixture(autouse=True)
def _catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    """One model at two rungs, one at none, as the account's catalogue last said."""
    listed = (
        Model(name=_MODEL, efforts=("high", "low")),
        Model(name="minimax/plain", efforts=()),
    )
    monkeypatch.setattr(models, "offered", offering(*listed))


def _mcode(**given: Any) -> MiniMaxCodeAgent:
    return MiniMaxCodeAgent(MiniMaxCodeAgentConfig(**_DEFAULTS | given))


def _turn(
    session_id: str = "s-1", answer: str = "done", **usage: int
) -> list[dict[str, Any]]:
    """What one plain turn prints."""
    return [
        {"type": "exec.started", "sessionId": session_id},
        {
            "type": "item.started",
            "item": {"type": "tool_call", "toolCall": {"id": "t1", "name": "bash"}},
        },
        {
            "type": "item.updated",
            "item": {
                "type": "tool_call",
                "toolCall": {"id": "t1", "name": "bash", "input": {"command": "ls"}},
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "tool_call",
                "toolCall": {"id": "t1", "name": "bash", "input": {"command": "ls"}},
            },
        },
        {"type": "item.updated", "item": {"type": "agent_message", "content": "do"}},
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "content": answer},
        },
        {"type": "item.completed", "item": {"type": "reasoning", "content": "hm"}},
        {
            "type": "turn.completed",
            "usage": usage,
            "model": {"providerId": "minimax", "modelId": "MiniMax-M3-0101"},
        },
        {"type": "exec.completed", "result": {"status": "succeeded"}},
    ]


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        (_MODEL, "high"),
        (_MODEL, ""),
        (_MODEL, "auto"),
        ("", "high"),
        ("other/x", "max"),
    ],
)
def test_taken_lets_through_what_the_catalogue_allows_or_does_not_know(
    model: str, effort: str
) -> None:
    taken(model, effort, "")


@pytest.mark.parametrize(
    ("model", "effort", "match"),
    [
        (_MODEL, "max", r"runs minimax/MiniMax-M3 high, low, not at 'max'"),
        ("minimax/plain", "high", r"at no rung at all"),
    ],
)
def test_taken_refuses_a_rung_the_model_lacks(
    model: str, effort: str, match: str
) -> None:
    with pytest.raises(Unserved, match=match):
        taken(model, effort, "")


def test_a_catalogue_that_cannot_be_read_refuses_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreadable(cli: str, provider: str = "") -> tuple[Model, ...]:
        raise OSError("gone")

    monkeypatch.setattr(models, "offered", unreadable)
    taken(_MODEL, "max", "")


@pytest.mark.parametrize(
    ("given", "error", "match"),
    [
        ({"effort": "max"}, Unserved, "not at 'max'"),
        ({"service_tier": "fast"}, Unserved, "service tier"),
    ],
)
def test_what_it_cannot_run_is_refused_where_it_is_made(
    given: dict[str, Any], error: type[Exception], match: str
) -> None:
    with pytest.raises(error, match=match):
        _mcode(**given)


def test_a_fence_that_cuts_the_network_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    with pytest.raises(Unfenced, match="grant it network=True"):
        _mcode(fence=Fence(read=("/",), write=("/tmp",), online=False))


def test_a_turn_is_exec_with_the_prompt_on_stdin(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    _mcode(effort="high").new(tmp_path)("--not a flag")
    proc = spawner.last
    assert proc.args == [
        "mcode",
        "exec",
        "--output-format",
        "stream-json",
        "--input",
        "-",
        "--no-ptc",
        "--cwd",
        str(tmp_path),
        "--model",
        _MODEL,
        "--effort",
        "high",
    ]
    assert proc.stdin is not None
    assert proc.stdin.lines == ["--not a flag"]


@pytest.mark.parametrize(
    ("given", "flags"),
    [
        (Fence(read=("/",), online=True), ["--permission", "full"]),
        (Fence(read=("/",), write=("/tmp",), online=True), ["--permission", "full"]),
        (None, []),
    ],
    ids=["writes-nothing", "writes-somewhere", "no-fence"],
)
def test_a_fenced_turn_asks_nothing_and_an_unfenced_one_is_told_nothing(
    monkeypatch: pytest.MonkeyPatch,
    spawner: Spawner,
    tmp_path: Path,
    given: Fence | None,
    flags: list[str],
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawner.answering(_turn())
    _mcode(fence=given).new(tmp_path)("go")
    argv = spawner.last.args
    assert argv[argv.index(str(tmp_path)) + 1 : argv.index("--model")] == flags


def test_a_fence_with_what_it_needs_of_its_own_writes_no_workdir_it_only_reads(
    monkeypatch: pytest.MonkeyPatch, spawner: Spawner, tmp_path: Path
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    work = tmp_path / "work"
    work.mkdir()
    spawner.answering(_turn())
    agent = _mcode(fence=Fence(read=("/",), write=(), online=True))
    agent.new(work)("go")

    held = agent.fenced()

    assert held is not None
    assert held.write
    assert not any(work.is_relative_to(one) for one in held.write)


def test_no_model_leaves_the_flag_off(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(_turn())
    _mcode(model="").new(tmp_path)("go")
    assert "--model" not in spawner.last.args


def test_a_turn_reads_its_events_and_cost(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(
        _turn(
            answer="the answer",
            inputTokens=10,
            outputTokens=4,
            cacheReadTokens=2,
            cacheWriteTokens=1,
        )
    )
    session = _mcode().new(tmp_path)
    events = list(session.stream("go"))
    said = [(one.kind, one.text) for one in events]
    assert said[:-1] == [
        ("tool", "bash ls"),
        ("text", "the answer"),
        ("reasoning", "hm"),
    ]
    result = events[-1]
    assert (result.kind, result.text) == ("result", "the answer")
    assert result.tokens == {"minimax/MiniMax-M3-0101": 17}
    assert dict(result.spent) == {
        "input": 10,
        "output": 4,
        "cache_read": 2,
        "cache_write": 1,
    }
    assert session.id == "s-1"
    assert session.named == "s-1"


def test_a_replaced_model_is_a_notice(spawner: Spawner, tmp_path: Path) -> None:
    turn = _turn(inputTokens=3)
    turn.insert(
        -1,
        {
            "type": "model.replaced",
            "requestedModel": {"providerId": "minimax", "modelId": "MiniMax-M4"},
            "actualModel": {"providerId": "minimax", "modelId": "MiniMax-M3-0101"},
            "tier": "runtime_fallback",
            "reason": "requested_model_not_in_runtime_catalog",
        },
    )
    spawner.answering(turn)
    events = list(_mcode().new(tmp_path).stream("go"))
    notices = [one.text for one in events if one.kind == "notice"]
    assert notices == [
        (
            "mcode ran minimax/MiniMax-M3-0101 instead of minimax/MiniMax-M4 "
            "(requested model not in runtime catalog)"
        )
    ]
    assert events[-1].tokens == {"minimax/MiniMax-M3-0101": 3}


def test_a_replacement_naming_the_same_model_says_nothing(
    spawner: Spawner, tmp_path: Path
) -> None:
    same = {"providerId": "minimax", "modelId": "MiniMax-M3"}
    turn = _turn()
    turn.insert(
        -1, {"type": "model.replaced", "requestedModel": same, "actualModel": same}
    )
    turn.insert(
        -1,
        {
            "type": "model.replaced",
            "requestedModel": same,
            "actualModel": {"modelId": "MiniMax-M3"},
        },
    )
    spawner.answering(turn)
    events = list(_mcode().new(tmp_path).stream("go"))
    assert not [one for one in events if one.kind == "notice"]


def test_the_next_turn_carries_the_session_on(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(_turn(session_id="s-9"))
    session = _mcode().new(tmp_path)
    session("one")
    session("two")
    first, second = spawner.started
    assert "--session" not in first.args
    assert second.args[-2:] == ["--session", "s-9"]


def test_a_task_is_a_subagent_bracketed_by_its_call(
    spawner: Spawner, tmp_path: Path
) -> None:
    call = {"id": "k", "name": "Task", "input": {"description": "look"}, "status": 1}
    spawner.answering(
        [
            {"type": "exec.started", "sessionId": "s"},
            {"type": "item.started", "item": {"type": "tool_call", "toolCall": call}},
            {"type": "item.completed", "item": {"type": "tool_call", "toolCall": call}},
            {"type": "exec.completed", "result": {"status": "succeeded"}},
        ]
    )
    events = list(_mcode().new(tmp_path).stream("go"))
    assert [(one.kind, one.text, one.whose) for one in events[:-1]] == [
        ("subagent", "Task look", "k"),
        ("subagent-ends", "Task look", "k"),
    ]


class _Verdict(BaseModel):
    ok: bool
    why: str = ""


def test_a_shaped_turn_sends_a_strict_schema_and_reads_the_output(
    spawner: Spawner, tmp_path: Path
) -> None:
    lines = _turn()
    lines[-1] = {
        "type": "exec.completed",
        "result": {"status": "succeeded", "output": {"ok": True, "why": "fine"}},
    }
    spawner.answering(lines)
    answered = _mcode().new(tmp_path)("judge", schema=_Verdict)
    assert answered == _Verdict(ok=True, why="fine")
    argv = spawner.last.args
    schema = json.loads(argv[argv.index("--output-schema") + 1])
    assert schema["required"] == ["ok", "why"]
    assert schema["additionalProperties"] is False


@pytest.mark.parametrize(
    ("ending", "match"),
    [
        ({"type": "turn.failed", "error": {"message": "the model refused"}}, "refused"),
        (
            {"type": "exec.completed", "result": {"status": "cancelled"}},
            "cancelled",
        ),
        (
            {
                "type": "exec.completed",
                "result": {"status": "failed", "error": {"message": "bad model"}},
            },
            "bad model",
        ),
    ],
)
def test_a_turn_that_says_it_failed_fails(
    spawner: Spawner, tmp_path: Path, ending: dict[str, Any], match: str
) -> None:
    spawner.answering([{"type": "exec.started", "sessionId": "s"}, ending])
    session = _mcode().new(tmp_path)
    with pytest.raises(Failed, match=match):
        session("go")
    with pytest.raises(RuntimeError):
        _ = session.id


def test_a_turn_that_says_nothing_fails(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering([])
    with pytest.raises(Failed, match="said nothing at all"):
        _mcode().new(tmp_path)("go")


def test_a_turn_naming_no_session_is_refused(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(
        [
            "not json",
            "[]",
            {"type": "exec.completed", "result": {"status": "succeeded"}},
        ]
    )
    with pytest.raises(ValueError, match="named no session"):
        _mcode().new(tmp_path)("go")


def _servers_seen(spawner: Spawner) -> list[dict[str, Any] | None]:
    """Has every turn answer as one plain turn, noting the `mcp.json` it was started with."""
    seen: list[dict[str, Any] | None] = []
    lines = _turn()

    def script(proc: Any) -> None:
        found = Path(proc.environ["MINIMAX_DATA_DIR"], "mcp.json")
        seen.append(json.loads(found.read_text()) if found.is_file() else None)
        proc.say(*lines)
        proc.exit(0)

    spawner.script = script
    return seen


def test_a_tool_the_flow_offers_is_a_server_beside_the_user_s(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    said = {"mcpServers": {"mine": {"command": "mine"}}, "other": 1}
    (real / "mcp.json").write_text(json.dumps(said))
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(real))
    seen = _servers_seen(spawner)
    agent = _mcode()
    session = agent.new(tmp_path)

    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "x")])
    session("one")
    session.offers(None)
    session("two")

    offered, taken_back = seen
    assert offered is not None
    assert offered["other"] == 1
    assert offered["mcpServers"]["mine"] == {"command": "mine"}
    bridge = agent.toolbox.command()
    assert offered["mcpServers"]["humanize"] == {
        "type": "stdio",
        "command": bridge[0],
        "args": bridge[1:],
    }
    # Nothing offered, nothing added: the user's servers as they wrote them.
    assert taken_back == said
    assert json.loads((real / "mcp.json").read_text()) == said


def test_a_user_s_mcp_json_that_cannot_be_read_refuses_the_tools(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "mcp.json").write_text("[1]")
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(real))
    _servers_seen(spawner)
    session = _mcode().new(tmp_path)
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "x")])

    with pytest.raises(Unrecoverable, match=r"mcp\.json is not a JSON object"):
        session("one")
    assert not spawner.started


def test_a_turn_that_keeps_memory_out_says_it_off_in_a_copy_of_the_config(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    # Inherited through a merge key, and a YAML 1.2 string that YAML 1.1 reads as false.
    said = (
        "base: &base\n  model: theirs\n<<: *base\nshell: off\n"
        "memory:\n  v2:\n    model: mine\n"
    )
    (real / "config.yaml").write_text(said)
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(real))
    seen: list[Any] = []
    lines = _turn()

    def script(proc: Any) -> None:
        found = Path(proc.environ["MINIMAX_DATA_DIR"], "config.yaml")
        seen.append(yaml.safe_load(found.read_text()))
        proc.say(*lines)
        proc.exit(0)

    spawner.script = script

    _mcode(memory=False).new(tmp_path)("go")

    (settings,) = seen
    assert settings == {
        "base": {"model": "theirs"},
        "model": "theirs",
        "shell": "off",
        "memory": {
            "v2": {"model": "mine", "writeEnabled": False, "recallEnabled": False},
            "enabled": False,
            "v2_enabled": False,
            "proactive": False,
        },
    }
    assert (real / "config.yaml").read_text() == said


def test_a_home_copies_in_nothing_through_a_link_to_what_its_agent_may_not_read(
    tmp_path: Path,
) -> None:
    """What the CLI's state links to, from where it writes that state, is taken in as judged.

    A migration record, and the session a turn carries on, each made a link to what the
    agent's fence keeps it from: the home is refused, as no try could build it. A day's
    directory made one: not listed. The directory of databases, not there where the agent may
    not write: not made, and the home refused.
    """
    denied = tmp_path / "denied"
    (denied / "12" / "10").mkdir(parents=True)
    (denied / "key").write_text("not the agent's\n")
    off_limits = os.path.realpath(denied)

    def readable(path: str) -> bool:
        return path != off_limits and not path.startswith(f"{off_limits}/")

    profile = backends.named("mcode")
    assert profile is not None
    made = homes.virtual(profile)
    assert made is not None
    spec = replace(
        made,
        merges=(
            (
                "hmz.harnessdrivers.builtin.mcode.mcode_agent:_unlinked",
                json.dumps({"session": "s1"}),
            ),
        ),
    )
    folder = "session_" + base64.urlsafe_b64encode(b"s1").decode().rstrip("=")
    for case, linked in (
        ("migration", "migration"),
        ("carried", f"sessions/2026/12/10/00-00-00-000-{folder}"),
        ("year", "sessions/2026"),
    ):
        real = tmp_path / case / ".minimax"
        (real / "v2" / linked).parent.mkdir(parents=True, exist_ok=True)
        (real / "v2" / linked).symlink_to(denied)
        under = tmp_path / case / "homes"
        under.mkdir()
        environ = {"HOME": str(tmp_path / case), "MINIMAX_DATA_DIR": str(real)}
        if case == "year":
            built = homes.build(spec, environ, under=under, readable=readable)
            assert not (built.at / "v2" / "sessions" / "2026").exists()
            built.drop()
            continue
        with pytest.raises(Unrecoverable, match="cannot be taken in"):
            homes.build(spec, environ, under=under, readable=readable)
    real = tmp_path / "databases" / ".minimax"
    (real / "v2").mkdir(parents=True)
    under = tmp_path / "databases" / "homes"
    under.mkdir()
    environ = {"HOME": str(tmp_path / "databases"), "MINIMAX_DATA_DIR": str(real)}
    kept_from = os.path.realpath(real)
    with pytest.raises(Unrecoverable, match="cannot be taken in"):
        homes.build(
            spec, environ, under=under, writable=lambda path: kept_from not in path
        )
    assert not (real / "v2" / "sqlite").exists()


def test_new_opens_a_minimax_session(tmp_path: Path) -> None:
    session = _mcode().new(tmp_path)
    assert isinstance(session, MiniMaxCodeSession)
    assert session.named is None


def test_an_agent_nobody_fenced_is_fenced_by_nothing(tmp_path: Path) -> None:
    agent = _mcode()
    agent.keeps = tmp_path
    assert agent.fenced() is None


def test_the_fence_of_a_grant_that_only_reads_still_writes_nothing_of_the_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """What its driver adds is where MiniMax Code locks itself, and nothing beside that."""
    monkeypatch.setattr(fence, "enforceable", fenceable)
    work, keeps = tmp_path / "work", tmp_path / "sessions"
    work.mkdir()
    drawn = fencing.fenced(
        Permission(preset="read-only", network=True),
        workdir=str(work),
        home=str(tmp_path / "home"),
        profile=None,
        environ={},
    )
    for kept in (None, keeps):
        agent = _mcode(fence=drawn)
        agent.keeps = kept
        held = agent.fenced()
        assert held is not None
        assert any(work.is_relative_to(one) for one in held.read)
        assert held.write
        for one in held.write:
            assert not work.is_relative_to(one), one
            assert not Path(one).is_relative_to(work), one
