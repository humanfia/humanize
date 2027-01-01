"""`qwen_driver.qwen_agent`: one Qwen Code process, spoken to in stream-json."""

from __future__ import annotations

import errno
import json
import os
import uuid
from typing import TYPE_CHECKING, Any, Self

import pytest
from pydantic import BaseModel

from hmz.coganchor import AnchorConfig, fence
from hmz.coganchor.agents import (
    Failed,
    Moment,
    Question,
    Unrecoverable,
    Unserved,
    driver,
)
from hmz.coganchor.agents.hooks import UNTABLED
from hmz.coganchor.agents.skills import Loaded
from hmz.coganchor.fence import Fence
from hmz.coganchor.homes import build
from hmz.coganchor.machines import AnchoredConfig
from hmz.coganchor.opened import Opened
from hmz.coganchor.owned import Refused
from qwen_driver.qwen_agent import (
    QwenCodeAgent,
    QwenCodeAgentConfig,
    QwenCodeSession,
)
from tests.support import standing
from tests.support.coganchor.doubles_u4 import fenceable
from tests.support.coganchor.doubles_u5 import (
    afar,
    carried,
    configured,
    heard,
    housed,
    line,
    option,
    spawning,
)

from ..support import client
from ..support.owner_scripted import Scripted

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from hmz.coganchor.agents.event import Event


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


_SYSTEM = "QWEN_CODE_SYSTEM_SETTINGS_PATH"


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own, so that no configuration of whoever runs it is read."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for one in (
        _SYSTEM,
        "QWEN_CODE_SYSTEM_DEFAULTS_PATH",
        "QWEN_HOME",
        "QWEN_CODE_TRUSTED_FOLDERS_PATH",
        "NODE_COMPILE_CACHE",
    ):
        monkeypatch.delenv(one, raising=False)
    # Nor the machine's own system layer, which is read before a fenced process starts.
    monkeypatch.setenv(_SYSTEM, str(tmp_path / "no-machine/settings.json"))


def _agent(**said: Any) -> QwenCodeAgent:
    return QwenCodeAgent(QwenCodeAgentConfig(**configured("qwen3-coder", said)))


def _owned(
    tmp_path: Path,
    rules: Sequence[tuple[str, str]] | None = None,
    *,
    online: bool = True,
    afar: bool = False,
    **said: Any,
) -> tuple[QwenCodeAgent, Scripted]:
    """An agent whose owner starts its CLI and holds it to those rules, and that owner."""
    agent = _agent(**said)
    heard(agent)
    owner = Scripted(tmp_path / uuid.uuid4().hex, tmp_path / "home/.qwen")
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    agent.owned = owner.session(work, rules, online=online, afar=afar)
    return agent, owner


def _message(*content: dict[str, Any], marked: str = "m1") -> str:
    return line(
        {
            "type": "assistant",
            "session_id": "qs-1",
            "message": {
                "id": marked,
                "content": list(content),
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        }
    )


def _result(said: str = "done", **more: Any) -> str:
    return line(
        {
            "type": "result",
            "session_id": "qs-1",
            "result": said,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 4,
                "cache_read_input_tokens": 2,
            },
            **more,
        }
    )


#: A turn as `qwen --output-format stream-json` writes one.
_TURN = (
    line({"type": "system", "subtype": "init", "session_id": "qs-1"}),
    _message(
        {"type": "thinking", "thinking": "hmm"},
        {"type": "tool_use", "name": "read_file", "input": {"path": "a.py"}},
        {"type": "text", "text": "done"},
    ),
    "not json at all\n",
    _result(),
)


def _answering(*said: str) -> Callable[[str], Iterable[str]]:
    """Answers every turn written to it with the same lines."""

    def answers(told: str) -> Iterable[str]:
        del told
        return said

    return answers


def _turn(session: QwenCodeSession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_qwen_is_driven_by_its_own_classes() -> None:
    assert driver("qwen") == (QwenCodeAgent, QwenCodeAgentConfig)
    agent = _agent()
    assert agent.backend == "qwen"
    assert isinstance(agent.new(), QwenCodeSession)
    assert QwenCodeAgent.counts == {"input", "output", "cache_read", "cache_write"}


def test_the_config_runs_the_cli_as_it_runs_itself_but_for_what_it_says() -> None:
    config = QwenCodeAgentConfig(model="m", effort="")
    assert config.headless_defaults
    assert config.compile_cache
    assert not config.partial_messages


def test_a_turn_is_a_user_line_and_the_events_it_answers_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session, "hello there")

    (process,) = spawned
    assert process.args[:5] == [
        "qwen",
        "--output-format",
        "stream-json",
        "--model",
        "qwen3-coder",
    ]
    assert process.args[-2:] == ["--input-format", "stream-json"]
    assert process.cwd == str(tmp_path)
    assert [json.loads(one) for one in process.told] == [
        {"type": "user", "message": {"role": "user", "content": "hello there"}}
    ]
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "read_file a.py"),
        ("text", "done"),
        ("result", "done"),
    ]
    result = events[-1]
    assert dict(result.spent) == {"input": 10, "output": 4, "cache_read": 2}
    assert result.tokens == {"qwen3-coder": 16}
    assert session.id == "qs-1"


def test_the_process_is_held_open_across_turns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session, "one")
    _turn(session, "two")

    (process,) = spawned
    assert [json.loads(one)["message"]["content"] for one in process.told] == [
        "one",
        "two",
    ]
    assert "--session-id" in process.args
    session.close()
    assert process.poll() is not None


def test_a_message_said_twice_is_shown_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    said = _message({"type": "text", "text": "once"})
    spawning(monkeypatch, answers=_answering(said, said, _result("once")))
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert [(one.kind, one.text) for one in events] == [
        ("text", "once"),
        ("result", "once"),
    ]


def test_partial_messages_stream_their_deltas_rather_than_the_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def delta(kind: str, field: str, words: str) -> str:
        return line(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": kind, field: words},
                },
            }
        )

    spawned = spawning(
        monkeypatch,
        answers=_answering(
            delta("thinking_delta", "thinking", "pondering"),
            delta("text_delta", "text", "do"),
            delta("text_delta", "text", "ne"),
            line({"type": "stream_event", "event": {"type": "message_stop"}}),
            _message({"type": "text", "text": "done"}),
            _result(),
        ),
    )
    agent = _agent(partial_messages=True)
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert "--include-partial-messages" in spawned[0].args
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "pondering"),
        ("text", "do"),
        ("text", "ne"),
        ("result", "done"),
    ]


_WRITERS = "edit,notebook_edit,write_file"
_WRITES = ("/somewhere",)


@pytest.mark.parametrize(
    ("said", "approval", "excluded"),
    [
        # No fence: an agent driven by hand is told nothing.
        ({}, None, None),
        ({"web_search": False}, None, "web_search,web_fetch"),
        # A fence that writes nothing: the writers withheld, the shell and monitor kept.
        ({"fence": Fence(online=True)}, "yolo", _WRITERS),
        (
            {"fence": Fence(online=False)},
            "yolo",
            f"{_WRITERS},web_search,web_fetch",
        ),
        # A fence that writes somewhere: every tool, the web decided by the network alone.
        ({"fence": Fence(write=_WRITES, online=True)}, "yolo", None),
        ({"fence": Fence(write=_WRITES, online=False)}, "yolo", "web_search,web_fetch"),
        (
            {"fence": Fence(write=_WRITES, online=True), "web_search": False},
            "yolo",
            "web_search,web_fetch",
        ),
    ],
)
def test_what_the_agent_may_do_goes_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    approval: str | None,
    excluded: str | None,
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    monkeypatch.setattr(fence, "enforceable", fenceable)
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    argv = spawned[0].args
    assert option(argv, "--approval-mode") == approval
    assert option(argv, "--exclude-tools") == excluded
    # Its warning about running at `yolo` hushed exactly where the fence holds the grant.
    hushed = (spawned[0].env or {}).get("QWEN_CODE_SUPPRESS_YOLO_WARNING")
    assert hushed == ("1" if approval == "yolo" else None)


def test_the_effort_is_merged_into_a_copy_of_the_user_s_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(_SYSTEM)
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    said = {
        "$version": 4,
        "model": {"name": "theirs"},
        "general": {"preventSystemSleep": True},
        "mcpServers": {"mine": {"command": "mine"}},
    }
    theirs.write_text(json.dumps(said))
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    homes = housed(monkeypatch, "QWEN_HOME")
    agent = _agent(effort="high")
    heard(agent)

    _turn(agent.new(tmp_path))

    env = spawned[0].env
    assert env is not None
    assert _SYSTEM not in env
    (home,) = homes
    settings = json.loads(home["settings.json"])
    assert settings["model"] == {"name": "theirs", "reasoningEffort": "high"}
    # What an unwatched turn defaults to, where the user said nothing of it.
    assert settings["general"] == {
        "preventSystemSleep": True,
        "enableAutoUpdate": False,
    }
    assert settings["mcpServers"] == {"mine": {"command": "mine"}}
    assert json.loads(theirs.read_text()) == said


def test_without_headless_defaults_none_is_said(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    homes = housed(monkeypatch, "QWEN_HOME")
    agent = _agent(effort="low", headless_defaults=False, compile_cache=False)
    heard(agent)

    _turn(agent.new(tmp_path))

    env = spawned[0].env
    (home,) = homes
    assert json.loads(home["settings.json"]) == {
        "$version": 4,
        "model": {"reasoningEffort": "low"},
    }
    assert env is not None
    assert "NODE_COMPILE_CACHE" not in env
    assert not (tmp_path / "home/.qwen/settings.json").exists()


@pytest.mark.parametrize("memory", [False, True])
# Started in the user's home too, whose `.qwen/settings.json` Qwen Code reads as theirs alone.
@pytest.mark.parametrize("homed", [False, True])
def test_a_turn_that_keeps_memory_out_says_it_off_and_has_none_of_the_users(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, memory: bool, homed: bool
) -> None:
    theirs = tmp_path / "home/.qwen"
    (theirs / "memories").mkdir(parents=True)
    (theirs / "memories/MEMORY.md").write_text("- what an earlier session noted\n")
    (theirs / "QWEN.md").write_text("## Qwen Added Memories\n- the codeword\n")
    (theirs / "AGENTS.md").write_text("the user's own instructions\n")
    said = {"memory": {"enableManagedAutoMemory": True, "enableTeamMemory": True}}
    (theirs / "settings.json").write_text(json.dumps(said))
    spawning(monkeypatch, answers=_answering(*_TURN))
    homes = housed(monkeypatch, "QWEN_HOME")
    agent = _agent(memory=memory)
    heard(agent)

    _turn(agent.new(theirs.parent if homed else tmp_path))

    (home,) = homes
    assert "AGENTS.md" in home
    assert json.loads((theirs / "settings.json").read_text()) == said
    if memory:
        assert {"QWEN.md", "memories/MEMORY.md"} <= home.keys()
        assert json.loads(home["settings.json"])["memory"] == said["memory"]
        return
    assert not {"QWEN.md", "memories/MEMORY.md"} & home.keys()
    assert json.loads(home["settings.json"])["memory"] == {
        "enableManagedAutoMemory": False,
        "enableManagedAutoDream": False,
        "enableTeamMemory": True,
    }


def test_the_flow_s_skills_are_lodged_in_the_virtual_home_not_the_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    skill = tmp_path / "flow/greet"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: greet\n---\n")
    spawning(monkeypatch, answers=_answering(*_TURN))
    homes = housed(monkeypatch, "QWEN_HOME")
    agent = _agent()
    agent.loads([Loaded("greet", skill)])
    heard(agent)
    work = tmp_path / "work"
    work.mkdir()

    _turn(agent.new(work))

    (home,) = homes
    assert "skills/greet/SKILL.md" in home
    assert not (work / ".agents").exists()
    assert not (tmp_path / "home/.qwen/skills").exists()


def test_an_unreadable_user_settings_file_refuses_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    theirs.write_text('{"a": 1 // theirs\n}')
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    heard(agent)

    with pytest.raises(Unrecoverable, match="comments"):
        _turn(agent.new(tmp_path))

    assert not spawned
    assert theirs.read_text() == '{"a": 1 // theirs\n}'


def test_a_new_effort_restarts_the_process_and_resumes_the_conversation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent(effort="low")
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    session.effort = "high"
    _turn(session)

    assert len(spawned) == 2
    assert option(spawned[1].args, "--resume") == "qs-1"


def test_an_error_result_fails_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(
        monkeypatch,
        answers=_answering(
            _result("", is_error=True, error={"message": "the turn could not finish"})
        ),
    )
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert "the turn could not finish" in str(failed.value.stderr)


def test_an_api_error_said_as_the_answer_fails_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_answering(_result("[API Error: the model is gone]")))
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert str(failed.value.stderr) == "the model is gone"


def test_a_process_that_exits_without_answering_fails_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def leaves(told: str) -> None:
        del told

    spawning(monkeypatch, answers=leaves, status=2, stderr="no way in\n")
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert failed.value.returncode == 2
    assert "no way in" in str(failed.value.stderr)


class _Verdict(BaseModel):
    done: bool


def test_a_shaped_turn_is_a_command_of_its_own_holding_the_schema(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(
        monkeypatch,
        answers=_answering(
            line({"type": "system", "session_id": "qs-1"}),
            _result('{"done": true}'),
        ),
    )
    agent = _agent()
    heard(agent)

    verdict = agent.new(tmp_path)("is it done?", schema=_Verdict)

    assert verdict == _Verdict(done=True)
    (process,) = spawned
    assert "--input-format" not in process.args
    assert json.loads(option(process.args, "--json-schema") or "")["properties"] == {
        "done": {"title": "Done", "type": "boolean"}
    }
    assert "".join(process.told).startswith("is it done?")


def test_a_closed_fence_is_left_as_it_is(tmp_path: Path) -> None:
    fence = Fence(write=(str(tmp_path),), online=False)

    assert _agent().natively(fence) is fence


def test_a_harness_on_another_machine_has_the_run_s_settings_merged_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent(effort="high", machine=afar(monkeypatch, tmp_path))
    heard(agent)

    _turn(agent.new(tmp_path))

    told = carried(spawned[0])
    assert told.variable == "QWEN_HOME"
    far = tmp_path / "far"
    (far / ".qwen").mkdir(parents=True)
    (far / ".qwen" / "settings.json").write_text('{"model": {"name": "theirs"}}')
    home = build(told, {"HOME": str(far)}, under=tmp_path)
    assert json.loads((home.at / "settings.json").read_text())["model"] == {
        "name": "theirs",
        "reasoningEffort": "high",
    }
    assert json.loads((far / ".qwen" / "settings.json").read_text()) == {
        "model": {"name": "theirs"}
    }


def test_before_a_turn_the_catalog_is_a_file_alone(tmp_path: Path) -> None:
    catalog = _agent().new(tmp_path).natives()

    assert [(one.sigil, one.name, one.how) for one in catalog] == [("@", "", "pass")]


def test_the_catalog_is_the_commands_the_last_turn_opened_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened = {"type": "system", "subtype": "init", "session_id": "qs-1"}
    turns = iter(
        [
            (line({**opened, "slash_commands": ["init", "review", "", 3]}), _result()),
            (line({**opened, "slash_commands": ["review"]}), _result()),
        ]
    )

    def answers(told: str) -> Iterable[str]:
        del told
        return next(turns)

    spawning(monkeypatch, answers=answers)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    first = session.natives()
    _turn(session)

    assert [(one.sigil, one.name, one.how) for one in first] == [
        ("/", "init", "pass"),
        ("/", "review", "pass"),
        ("@", "", "pass"),
    ]
    assert [one.name for one in session.natives() if one.sigil == "/"] == ["review"]


def test_a_native_line_is_written_as_it_was_typed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    heard(agent)

    list(agent.new(tmp_path).stream("/review @a.py", native=True))

    (process,) = spawned
    assert [json.loads(one)["message"]["content"] for one in process.told] == [
        "/review @a.py"
    ]


_TRUST_ON = '{"security": {"folderTrust": {"enabled": true}}} // the administrator\'s\n'


def _policed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, system: str = _TRUST_ON
) -> Path:
    """A system settings file saying `system`, and the folder a fenced agent works in."""
    at = tmp_path / "etc/settings.json"
    at.parent.mkdir(parents=True)
    at.write_text(system)
    monkeypatch.setenv(_SYSTEM, str(at))
    monkeypatch.setattr(fence, "enforceable", fenceable)
    work = tmp_path / "work/repo"
    work.mkdir(parents=True)
    return work


def _trusting(tmp_path: Path, rules: dict[str, str]) -> None:
    trusts = tmp_path / "home/.qwen/trustedFolders.json"
    trusts.parent.mkdir(parents=True, exist_ok=True)
    trusts.write_text(json.dumps(rules))


def test_a_folder_folder_trust_has_not_trusted_runs_at_default_said_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work = _policed(monkeypatch, tmp_path)
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent(fence=Fence(write=_WRITES, online=True))
    heard(agent)

    first = _turn(agent.new(work))
    second = _turn(agent.new(work))

    assert len(spawned) == 2
    for process in spawned:
        assert option(process.args, "--approval-mode") == "default"
        assert "QWEN_CODE_SUPPRESS_YOLO_WARNING" not in (process.env or {})
        assert option(process.args, "--allowed-tools") == (
            "run_shell_command,monitor,edit,write_file"
        )
    (notice,) = [one for one in [*first, *second] if one.kind == "notice"]
    assert "etc/settings.json turns folder trust on" in notice.text
    assert "runs at default" in notice.text


@pytest.mark.parametrize(
    ("rules", "mode"),
    [
        ({"{work}": "TRUST_FOLDER"}, "yolo"),
        ({"{work}/../..": "TRUST_FOLDER"}, "yolo"),
        ({"{work}/child": "TRUST_PARENT"}, "yolo"),
        ({"{work}/": "TRUST_PARENT"}, "yolo"),
        ({"{work}/..": "TRUST_FOLDER", "{work}": "DO_NOT_TRUST"}, "default"),
        ({"{work}/..": "DO_NOT_TRUST", "{work}": "TRUST_FOLDER"}, "yolo"),
        ({"{work}/elsewhere": "TRUST_FOLDER"}, "default"),
    ],
)
def test_the_deepest_trusted_folders_rule_over_the_folder_decides(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    rules: dict[str, str],
    mode: str,
) -> None:
    work = _policed(monkeypatch, tmp_path)
    _trusting(tmp_path, {key.format(work=work): value for key, value in rules.items()})
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent(fence=Fence(online=True))
    heard(agent)

    _turn(agent.new(work))

    assert option(spawned[0].args, "--approval-mode") == mode


@pytest.mark.parametrize(
    ("system", "mode"),
    [
        # The user's own layer turns it on where the machine's says nothing.
        ("{}", "default"),
        # And the machine's outranks theirs.
        ('{"security": {"folderTrust": {"enabled": false}}}', "yolo"),
    ],
)
def test_the_system_layer_outranks_the_user_s(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, system: str, mode: str
) -> None:
    work = _policed(monkeypatch, tmp_path, system)
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    theirs.write_text(json.dumps({"security": {"folderTrust": {"enabled": True}}}))
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent(fence=Fence(online=True))
    heard(agent)

    _turn(agent.new(work))

    assert option(spawned[0].args, "--approval-mode") == mode


def test_an_agent_with_no_fence_is_told_nothing_whatever_the_policy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work = _policed(monkeypatch, tmp_path)
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(work))

    assert option(spawned[0].args, "--approval-mode") is None
    assert "notice" not in [one.kind for one in events]


def test_hooks_the_system_layer_turns_off_refuse_the_turn_before_a_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work = _policed(monkeypatch, tmp_path, '{"disableAllHooks": true}')
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda _occasion: None)
    heard(agent)

    with pytest.raises(Unrecoverable, match="disableAllHooks"):
        _turn(agent.new(work))

    assert spawned == []


@pytest.mark.parametrize(
    ("trusts", "refused"), [({"{work}": "TRUST_FOLDER"}, True), ({}, False)]
)
def test_hooks_a_trusted_workspace_turns_off_refuse_the_turn_too(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    trusts: dict[str, str],
    refused: bool,
) -> None:
    # An untrusted folder's own settings are not read at all, its `true` included.
    work = _policed(monkeypatch, tmp_path)
    _trusting(tmp_path, {key.format(work=work): value for key, value in trusts.items()})
    (work / ".qwen").mkdir()
    (work / ".qwen/settings.json").write_text('{"disableAllHooks": true}')
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent()
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda _occasion: None)
    heard(agent)

    if refused:
        with pytest.raises(Unrecoverable, match=r"\.qwen/settings\.json"):
            _turn(agent.new(work))
    else:
        _turn(agent.new(work))
    assert len(spawned) == (0 if refused else 1)


@pytest.mark.parametrize(
    ("memory", "system", "refused"),
    [
        (False, {"memory": {"enableManagedAutoMemory": True}}, True),
        # The table, or the switch, said null over the run's: the default, which is on.
        (False, {"memory": None}, True),
        (False, {"memory": {"enableManagedAutoMemory": None}}, True),
        # Consolidation alone runs nothing while auto-memory is off.
        (False, {"memory": {"enableManagedAutoDream": True}}, False),
        (True, {"memory": {"enableManagedAutoMemory": True}}, False),
    ],
)
def test_a_memory_the_system_layer_turns_on_refuses_a_turn_that_keeps_it_out(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    memory: bool,
    system: dict[str, Any],
    refused: bool,
) -> None:
    work = _policed(monkeypatch, tmp_path, json.dumps(system))
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent = _agent(memory=memory)
    heard(agent)

    if refused:
        with pytest.raises(Unrecoverable, match=r"memory\.enableManagedAutoMemory"):
            _turn(agent.new(work))
    else:
        _turn(agent.new(work))
    assert len(spawned) == (0 if refused else 1)


def test_a_memory_a_far_workspace_turns_on_refuses_a_turn_kept_here(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Read off the work's machine, the folder trusted or not where this one mirrors it."""
    _policed(monkeypatch, tmp_path)
    mirror = tmp_path / "mirror"
    (mirror / "desk/.qwen").mkdir(parents=True)
    (mirror / "desk/.qwen/settings.json").write_text("{}")
    _trusting(tmp_path, {str(mirror): "TRUST_FOLDER"})
    there = {
        "/far/desk/.qwen/settings.json": b'{"memory": {"enableManagedAutoMemory": true}}'
    }

    class Far:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self, path: str) -> bytes:
            return there[path]

    def at(_cls: type[Opened], anchor: AnchorConfig) -> tuple[Far, str]:
        del anchor
        return Far(), "/far"

    monkeypatch.setattr(Opened, "at", classmethod(at))
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    anchor = AnchorConfig(target="ssh://box", workspace="/far", shadow=str(mirror))
    agent = _agent(memory=False, machine=AnchoredConfig(anchor=anchor))
    heard(agent)

    with pytest.raises(Unrecoverable, match=r"/far/desk/\.qwen/settings\.json turns"):
        _turn(agent.new("/far/desk"))
    assert not spawned


def _asking(request: dict[str, Any]) -> Callable[[str], Iterable[str]]:
    """Asks one control request on the first turn, and finishes the turn once answered."""

    def answers(told: str) -> Iterable[str]:
        if json.loads(told).get("type") == "control_response":
            return _TURN
        asks = {"type": "control_request", "request_id": "r1", "request": request}
        return [line(asks)]

    return answers


def _replied(told: list[str]) -> dict[str, Any]:
    (replied,) = [
        json.loads(one)["response"]
        for one in told
        if json.loads(one)["type"] == "control_response"
    ]
    assert replied["request_id"] == "r1"
    return replied


def test_a_tool_qwen_asks_leave_for_is_granted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = {"subtype": "can_use_tool", "tool_name": "edit", "input": {"path": "a"}}
    spawned = spawning(monkeypatch, answers=_asking(asked))
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert events[-1].text == "done"
    assert _replied(spawned[0].told) == {
        "subtype": "success",
        "request_id": "r1",
        "response": {"behavior": "allow"},
    }


@pytest.mark.parametrize(("answer", "behavior"), [("blue", "allow"), (None, "deny")])
def test_a_question_for_its_user_is_put_to_whoever_answers_for_the_agent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: str | None,
    behavior: str,
) -> None:
    question = {"question": "Which?", "options": [{"label": "blue"}, {"label": "red"}]}
    asked = {
        "subtype": "can_use_tool",
        "tool_name": "ask_user_question",
        "input": {"questions": [question]},
    }
    spawned = spawning(monkeypatch, answers=_asking(asked))
    agent = _agent()
    heard(agent)
    put: list[Question] = []

    def ask(question: Question) -> str | None:
        put.append(question)
        return answer

    agent.ask = ask

    _turn(agent.new(tmp_path))

    assert [(one.text, one.options) for one in put] == [("Which?", ("blue", "red"))]
    replied = _replied(spawned[0].told)["response"]
    assert replied["behavior"] == behavior
    if answer is not None:
        assert replied["updatedInput"]["answers"] == {"0": "blue"}


def test_a_control_request_not_served_here_is_answered_with_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_asking({"subtype": "hook_callback"}))
    agent = _agent()
    heard(agent)

    _turn(agent.new(tmp_path))

    assert _replied(spawned[0].told)["subtype"] == "error"


@pytest.mark.parametrize("is_owned", [False, True])
def test_a_mode_qwen_says_it_moved_itself_to_is_said_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, is_owned: bool
) -> None:
    moved = {
        "type": "system",
        "subtype": "init",
        "session_id": "qs-1",
        "permission_mode": "default",
    }
    spawning(monkeypatch, answers=_answering(line(moved), *_TURN[1:]))
    monkeypatch.setattr(fence, "enforceable", fenceable)
    if is_owned:
        agent, _ = _owned(tmp_path, [("/", "read")])
    else:
        agent = _agent(fence=Fence(online=True))
        heard(agent)
    session = agent.new(tmp_path)

    said = [*_turn(session), *_turn(session)]

    (notice,) = [one for one in said if one.kind == "notice"]
    assert notice.text == (
        "qwen: it moved itself off yolo, so it runs at default, where what it asks is"
        " granted"
    )


def test_the_run_s_settings_are_merged_in_the_home_an_owner_builds_not_in_the_user_s(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    said = json.dumps({"model": {"name": "theirs"}, "general": {"vimMode": True}})
    theirs.write_text(said)
    spawning(monkeypatch, answers=_answering(*_TURN))
    agent, owner = _owned(tmp_path, effort="high")

    _turn(agent.new(tmp_path / "work"))

    settings = json.loads(owner.written["settings.json"])
    assert settings["model"] == {"name": "theirs", "reasoningEffort": "high"}
    assert settings["general"]["vimMode"] is True
    assert settings["general"]["enableAutoUpdate"] is False
    assert not owner.opened[0].get("without")
    assert not owner.opened[0].get("scoped")
    assert theirs.read_text() == said


def test_settings_an_owner_reads_that_are_not_plain_json_refuse_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    theirs.write_text("// mine\n{}")
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent, _ = _owned(tmp_path)

    with pytest.raises(Unrecoverable, match="cannot be read as plain JSON"):
        _turn(agent.new(tmp_path / "work"))

    assert not spawned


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
def test_settings_an_owner_could_not_read_as_text_refuse_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, lets: bool, mode: int
) -> None:
    """Rather than go missing from it unsaid; those its permission keeps from it are none."""
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    theirs.write_bytes(b'{"a": "\xff"}' if mode else b"{}")
    theirs.chmod(mode)
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent, _ = _owned(tmp_path)

    def permits(*, write: bool) -> Callable[[str], bool]:
        del write
        return lambda path: bool(path) and lets

    monkeypatch.setattr(agent, "permits", permits)

    if lets:
        with pytest.raises(Unrecoverable, match="cannot be read as plain JSON"):
            _turn(agent.new(tmp_path / "work"))
        assert not spawned
    else:
        _turn(agent.new(tmp_path / "work"))
        assert spawned


def test_an_owner_is_asked_for_a_home_without_the_memory_a_turn_keeps_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_answering(*_TURN))
    agent, owner = _owned(tmp_path, memory=False)

    _turn(agent.new(tmp_path / "work"))

    assert {"QWEN.md", "memories"} <= set(owner.opened[0]["without"])
    assert not owner.opened[0].get("scoped")
    settings = json.loads(owner.written["settings.json"])
    assert settings["memory"]["enableManagedAutoMemory"] is False


def test_an_owner_is_asked_for_the_memory_of_a_flow_s_own_in_place_of_the_user_s(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_answering(*_TURN))
    agent, owner = _owned(tmp_path, memory_dir=tmp_path / "kept")

    _turn(agent.new(tmp_path / "work"))

    (asked,) = owner.opened
    assert asked["without"] == ["QWEN.md"]
    assert str(tmp_path / "kept/memories") in str(asked["scoped"])


@pytest.mark.parametrize(
    ("access", "online", "excluded"),
    [
        # Open, which nobody watches either.
        (None, True, None),
        ("read", True, _WRITERS),
        ("read", False, f"{_WRITERS},web_search,web_fetch"),
        ("write", True, None),
        ("write", False, "web_search,web_fetch"),
    ],
)
def test_an_owner_s_permission_is_said_as_a_fence_s_was(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    access: str | None,
    online: bool,
    excluded: str | None,
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    rules = (
        None if access is None else [("/", "read"), (str(tmp_path / "work"), access)]
    )
    agent, _ = _owned(tmp_path, rules, online=online)

    _turn(agent.new(tmp_path / "work"))

    argv = spawned[0].args
    assert option(argv, "--approval-mode") == "yolo"
    assert option(argv, "--exclude-tools") == excluded
    assert (spawned[0].env or {}).get("QWEN_CODE_SUPPRESS_YOLO_WARNING") == "1"


def test_a_folder_an_owner_s_turn_may_write_and_nobody_trusts_runs_at_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _policed(monkeypatch, tmp_path)
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent, _ = _owned(tmp_path, [(str(tmp_path / "work"), "write")])

    said = _turn(agent.new(tmp_path / "work"))

    assert option(spawned[0].args, "--approval-mode") == "default"
    (notice,) = [one for one in said if one.kind == "notice"]
    assert "runs at default" in notice.text


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        # Said as the person has it, who knows nothing of where this machine shows it.
        (
            b'{"memory": {"enableManagedAutoMemory": true}}',
            "qwen: the project's .qwen/settings.json on the machine of its work turns memory.",
        ),
        (b"{}", ""),
        (None, ""),
        # What the permission keeps from it, its Qwen Code cannot read either.
        ("HarnessSandboxed", ""),
        ("EnvUnreachable", "it is not read"),
    ],
)
def test_a_memory_a_far_workspace_turns_on_is_read_by_the_owner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: bytes | str | None,
    why: str,
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    rules = [(str(tmp_path / "work"), "write")]
    agent, owner = _owned(tmp_path, rules, afar=True, memory=False)
    if isinstance(answer, str):
        refused = Refused(errno.EACCES, "it is not read")
        refused.kind = answer
        owner.files[".qwen/settings.json"] = refused
    elif answer is not None:
        owner.files[".qwen/settings.json"] = answer

    if why:
        with pytest.raises((Unrecoverable, OSError)) as refused:
            _turn(agent.new(tmp_path / "work"))
        assert why in str(refused.value)
        assert str(tmp_path / "work") not in str(refused.value)
        assert not spawned
    else:
        _turn(agent.new(tmp_path / "work"))
        assert len(spawned) == 1


def test_a_hook_that_may_refuse_is_told_to_no_qwen_an_owner_keeps_in_a_mirror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_TURN))
    agent, _ = _owned(tmp_path, afar=True)
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda _: None)

    with pytest.raises(Unserved) as refused:
        _turn(agent.new(tmp_path / "work"))

    assert str(refused.value) == UNTABLED
    assert not spawned
