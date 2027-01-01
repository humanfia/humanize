"""opencode's driver: one `opencode run` per turn, read back from its JSON."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers._internal.fence import Fence
from hmz.harnessdrivers._engine.harnessed import driver
from hmz.harnessdrivers._engine.owned import Edits, Housed
from hmz.harnessdrivers._shared.opencode import opencode_agent
from hmz.harnessdrivers._shared.opencode.opencode_agent import (
    OpencodeAgent,
    OpencodeAgentConfig,
    OpencodeSession,
)
from hmz.harnessdrivers.engine import Failed, Loaded, Unserved
from tests.support import standing
from tests.support.harness.doubles_u5 import (
    configured,
    heard,
    line,
    option,
    spawning,
)

from ..support.owner_scripted import Held, Scripted

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.harnessdrivers.engine import Event


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    standing.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)
    run = opencode_agent.run

    def legacy(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if argv[-1] == "--version":
            return subprocess.CompletedProcess(argv, 0, "1.19.6\n", "")
        if argv[-2:-1] == ["export"]:
            result = json.dumps({"info": {"id": argv[-1]}})
            return subprocess.CompletedProcess(argv, 0, result, "")
        return run(argv, **kwargs)

    monkeypatch.setattr(opencode_agent, "run", legacy)


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own, so that no configuration of whoever runs it is read."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)


def _agent(held: Held | None = None, **said: Any) -> OpencodeAgent:
    agent = OpencodeAgent(OpencodeAgentConfig(**configured("anthropic/sonnet", said)))
    return agent if held is None else held.on(agent)


def _held(
    work: Path,
    rules: Sequence[tuple[str, str]] | None,
    *,
    online: bool = True,
    where: str = "here",
    whole: bool = False,
    **said: Any,
) -> tuple[OpencodeAgent, Scripted]:
    """An agent whose owner starts its CLI and holds it to those rules, and that owner."""
    agent = _agent(**said)
    heard(agent)
    user = Path.home() / ".local/share/opencode"
    owner = Scripted(work.parent, user)
    agent.owned = owner.session(work, rules, online=online, whole=whole, where=where)
    return agent, owner


def _turn(session: OpencodeSession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def _says(kind: str, **said: Any) -> str:
    return line({"type": kind, "sessionID": "ses_1", **said})


#: A turn as `opencode run --format json` writes one: a thought, a tool, the answer, the cost.
_TURN = [
    _says("reasoning", part={"id": "r1", "text": "thinking it over"}),
    _says(
        "tool_use",
        part={"id": "t1", "tool": "bash", "state": {"input": {"command": "ls -la"}}},
    ),
    _says("text", part={"id": "p1", "text": "all done"}),
    _says(
        "step_finish",
        part={
            "tokens": {
                "input": 10,
                "output": 5,
                "reasoning": 2,
                "cache": {"read": 3, "write": 1},
            }
        },
    ),
    "a plain line among the JSON\n",
]


def test_opencode_is_driven_by_its_own_classes() -> None:
    assert driver("opencode") == (OpencodeAgent, OpencodeAgentConfig)
    agent = _agent()
    assert agent.backend == "opencode"
    assert isinstance(agent.new(), OpencodeSession)
    assert OpencodeSession.protocol


def test_it_counts_every_kind_of_token_a_step_reports() -> None:
    assert OpencodeAgent.counts == {
        "input",
        "output",
        "reasoning",
        "cache_read",
        "cache_write",
    }


@pytest.mark.parametrize("named", ["two words", "tab\there", " "])
def test_a_cli_agent_name_with_a_space_is_refused(named: str) -> None:
    with pytest.raises(ValueError, match="cli_agent"):
        OpencodeAgentConfig(model="m", effort="", cli_agent=named)


def test_turning_the_table_off_refuses_a_web_it_would_withhold() -> None:
    with pytest.raises(Unserved, match="web_search=False"):
        OpencodeAgentConfig(
            model="m", effort="", permission_table=False, web_search=False
        )


@pytest.mark.parametrize("said", [{}, {"web_search": True}])
def test_turning_the_table_off_is_fine_where_it_withholds_nothing(
    said: dict[str, Any],
) -> None:
    config = OpencodeAgentConfig(model="m", effort="", permission_table=False, **said)
    assert config.permission_table is False


def test_a_turn_is_one_run_reading_the_prompt_on_stdin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session, "-- a prompt that starts with dashes")

    (process,) = spawned
    assert process.args == [
        "opencode",
        "run",
        "--format",
        "json",
        "--dir",
        str(tmp_path),
        "--model",
        "anthropic/sonnet",
        "--auto",
    ]
    assert process.told == ["-- a prompt that starts with dashes"]
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "thinking it over"),
        ("tool", "bash ls -la"),
        ("text", "all done"),
        ("result", "all done"),
    ]


def test_every_turn_keeps_its_session_in_the_database_its_driver_reads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("OPENCODE_DB", "/elsewhere/mine.db")
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    heard(agent)

    _turn(agent.new(tmp_path))

    assert (spawned[0].env or {})["OPENCODE_DB"] == "opencode.db"


def test_a_turn_reports_what_every_step_cost(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, opening=[*_TURN, *_TURN[-2:]])
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    result = _turn(session)[-1]

    assert result.tokens == {"anthropic/sonnet": 42}
    assert dict(result.spent) == {
        "input": 20,
        "output": 10,
        "reasoning": 4,
        "cache_read": 6,
        "cache_write": 2,
    }
    assert session.spent()["input"] == 20


def test_a_part_written_twice_is_said_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, opening=[*_TURN, *_TURN])
    agent = _agent()
    heard(agent)

    kinds = [one.kind for one in _turn(agent.new(tmp_path))]

    assert kinds == ["reasoning", "tool", "text", "result"]


def test_the_next_turn_resumes_the_session_the_first_one_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    _turn(session)

    assert session.id == "ses_1"
    assert "--session" not in spawned[0].args
    assert option(spawned[1].args, "--session") == "ses_1"


@pytest.mark.parametrize(
    ("said", "flags"),
    [
        ({"effort": "high"}, ["--variant", "high"]),
        ({"cli_agent": "plan"}, ["--agent", "plan"]),
        ({"thinking": True}, ["--thinking"]),
        ({"pure": True}, ["--pure"]),
        ({"unattended": True}, ["--auto"]),
    ],
)
def test_what_the_agent_is_configured_with_goes_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    flags: list[str],
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    argv = spawned[0].args
    at = argv.index(flags[0])
    assert argv[at : at + len(flags)] == flags


@pytest.mark.parametrize("held", [Held(), Held(write=("/",)), Held(online=False), None])
def test_a_turn_is_asked_nothing_whatever_it_is_held_to(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, held: Held | None
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent(held=held)
    heard(agent)

    _turn(agent.new(tmp_path))

    assert "--auto" in spawned[0].args


@pytest.mark.parametrize("held", [None, Held(write=("/",))])
def test_an_attended_turn_carries_no_auto_approval(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, held: Held | None
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent(held=held, unattended=False)
    heard(agent)

    _turn(agent.new(tmp_path))

    assert "--auto" not in spawned[0].args


#: The web tools of opencode's table: its page fetcher, its web search and its code search.
_REACHES = ("webfetch", "websearch", "codesearch")


def _permitted(spawned_env: dict[str, str] | None) -> dict[str, Any] | None:
    said = (spawned_env or {}).get("OPENCODE_PERMISSION")
    return None if said is None else json.loads(said)


@pytest.mark.parametrize(
    ("said", "table"),
    [
        # Held to nothing: every tool, and the web as its own default is.
        ({}, {"edit": "allow", "bash": "allow"}),
        ({"permission_table": True}, {"edit": "allow", "bash": "allow"}),
        # Held to writing nothing: the file-writing tool withheld, the shell kept.
        ({"held": Held(read=("/",))}, {"edit": "deny", "bash": "allow"}),
        (
            {"held": Held(read=("/",), online=False)},
            {"edit": "deny", "bash": "allow"} | dict.fromkeys(_REACHES, "deny"),
        ),
        # One that writes somewhere: every tool; the web as `web_search` and the network say.
        ({"held": Held(write=("/",))}, {"edit": "allow", "bash": "allow"}),
        (
            {"held": Held(write=("/",)), "web_search": True},
            {"edit": "allow", "bash": "allow"} | dict.fromkeys(_REACHES, "allow"),
        ),
        (
            {"held": Held(write=("/",), online=False), "web_search": True},
            {"edit": "allow", "bash": "allow"} | dict.fromkeys(_REACHES, "deny"),
        ),
        (
            {"held": Held(write=("/",)), "web_search": False},
            {"edit": "allow", "bash": "allow"} | dict.fromkeys(_REACHES, "deny"),
        ),
        (
            {"web_search": True},
            {"edit": "allow", "bash": "allow"} | dict.fromkeys(_REACHES, "allow"),
        ),
        (
            {"web_search": False},
            {"edit": "allow", "bash": "allow"} | dict.fromkeys(_REACHES, "deny"),
        ),
        ({"held": Held(write=("/",)), "permission_table": False}, None),
    ],
)
def test_what_the_agent_may_do_is_a_table_in_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    table: dict[str, str] | None,
) -> None:
    monkeypatch.delenv("OPENCODE_PERMISSION", raising=False)
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    assert _permitted(spawned[0].env) == table


def test_an_error_event_fails_the_turn_whatever_it_exited_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(
        monkeypatch,
        opening=[
            _says("text", part={"id": "p1", "text": "partial"}),
            _says("error", error={"name": "Oops", "data": {"message": "bad thing"}}),
        ],
    )
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert "bad thing" in str(failed.value.stderr)
    assert failed.value.output == "partial"


def test_a_turn_that_says_nothing_at_all_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch)
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert "said nothing at all" in str(failed.value.stderr)


def test_a_run_that_exits_nonzero_fails_with_what_it_said(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, opening=_TURN[:1], status=3, stderr="crashed hard\n")
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert failed.value.returncode == 3
    assert "crashed hard" in str(failed.value.stderr)


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("http://gw.example:8080/v1", "gw.example:8080"),
        ("http://[::1]:8080/v1", "[::1]:8080"),
    ],
)
def test_a_fence_lets_through_the_host_its_provider_is_configured_at(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, work: Path, url: str, host: str
) -> None:
    configured = tmp_path / "config" / "opencode"
    configured.mkdir(parents=True)
    (configured / "opencode.json").write_text(
        json.dumps({"provider": {"local": {"options": {"baseURL": url}}}})
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))

    spawning(monkeypatch, opening=_TURN)
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    _turn(agent.new(work))

    assert _reached(owner) == [host]


@pytest.mark.parametrize(
    "written", [None, "not json", json.dumps({"provider": {"other": {}}})]
)
def test_a_fence_is_left_alone_where_no_provider_is_configured(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, work: Path, written: str | None
) -> None:
    configured = tmp_path / "opencode"
    configured.mkdir()
    if written is not None:
        (configured / "opencode.json").write_text(written)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    spawning(monkeypatch, opening=_TURN)
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    _turn(agent.new(work))

    assert _reached(owner) == []


@pytest.mark.parametrize(
    "where",
    ["config.json", "opencode.jsonc", "OPENCODE_CONFIG", "OPENCODE_CONFIG_CONTENT"],
)
def test_a_fence_reads_the_provider_from_every_config_the_cli_reads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, work: Path, where: str
) -> None:
    configured = tmp_path / "config" / "opencode"
    configured.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("GATEWAY_HOST", "gw.example")
    written = """{
      // the CLI reads its config with comments in it
      "provider": {"local": {"options": {"baseURL": "https://{env:GATEWAY_HOST}:8443"}}},
    }"""
    if where == "OPENCODE_CONFIG_CONTENT":
        monkeypatch.setenv(where, written)
    elif where == "OPENCODE_CONFIG":
        (tmp_path / "custom.jsonc").write_text(written)
        monkeypatch.setenv(where, str(tmp_path / "custom.jsonc"))
    else:
        (configured / where).write_text(written)

    spawning(monkeypatch, opening=_TURN)
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    _turn(agent.new(work))

    assert _reached(owner) == ["gw.example:8443"]


def test_a_fence_lets_through_the_provider_the_last_config_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, work: Path
) -> None:
    configured = tmp_path / "opencode"
    configured.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    def at(url: str) -> str:
        return json.dumps({"provider": {"local": {"options": {"baseURL": url}}}})

    (configured / "opencode.json").write_text(at("https://first.example"))
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", at("https://last.example"))

    spawning(monkeypatch, opening=_TURN)
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    _turn(agent.new(work))

    assert _reached(owner) == ["last.example"]


def _fenced_table(
    monkeypatch: pytest.MonkeyPatch, work: Path, **said: Any
) -> dict[str, Any]:
    monkeypatch.delenv("OPENCODE_PERMISSION", raising=False)
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent(**said)
    heard(agent)
    _turn(agent.new(work))
    table = _permitted(spawned[0].env)
    assert table is not None
    return table


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """A checkout to work in, which is what opencode reads a tool's paths relative to."""
    at = tmp_path / "work"
    (at / ".git").mkdir(parents=True)
    return at


def test_a_fence_narrows_the_file_tools_to_what_it_lets_be_read_and_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, work: Path
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    held = Held(read=(str(shared),), write=(str(work),), online=False)

    table = _fenced_table(monkeypatch, work, held=held)

    edit, read = table["edit"], table["read"]
    # Read last rule first: the workdir is everything, less what climbs out of it.
    assert next(iter(edit)) == "*"
    assert edit["*"] == "allow"
    assert edit["../*"] == "deny"
    assert list(edit).index("../*") > list(edit).index("*")
    assert "../shared/*" not in edit
    assert next(iter(read)) == "*"
    assert read["../*"] == "deny"
    assert read["../shared"] == read["../shared/*"] == "allow"
    # What opencode asks about before a `.env` is read is said again beneath each root.
    assert read["*.env"] == read["../shared/*.env"] == "ask"
    assert read["*.env.example"] == "allow"
    outside = table["external_directory"]
    assert next(iter(outside)) == "*"
    assert outside["*"] == "deny"
    assert outside[f"{work}/*"] == outside[f"{shared}/*"] == "allow"
    assert {table[named] for named in _REACHES} == {"deny"}


def test_a_fence_that_writes_nothing_never_widens_its_denied_edit(
    monkeypatch: pytest.MonkeyPatch, work: Path
) -> None:
    # Nothing written but what the CLI itself is granted, which is not the agent's to edit.
    held = Held(read=(str(work),), online=True)

    table = _fenced_table(monkeypatch, work, held=held, web_search=True)

    assert table["edit"] == "deny"
    assert table["bash"] == "allow"
    assert {table[named] for named in _REACHES} == {"allow"}


def test_a_fence_that_lets_everything_be_read_says_nothing_of_reading(
    monkeypatch: pytest.MonkeyPatch, work: Path
) -> None:
    held = Held(read=("/",), write=(str(work),))

    table = _fenced_table(monkeypatch, work, held=held)

    assert "read" not in table
    assert "external_directory" not in table
    assert isinstance(table["edit"], dict)


def test_the_flows_skills_are_named_in_its_config_and_nothing_is_mounted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Theirs, with a comment in it, as opencode reads one.
    monkeypatch.setenv(
        "OPENCODE_CONFIG_CONTENT",
        '{\n  // theirs\n  "skills": {"paths": ["/theirs"]},\n}',
    )
    skill = tmp_path / "flow" / "review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: review\n---\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    agent.loads([Loaded("review", skill)])
    heard(agent)
    session = agent.new(work)

    _turn(session)
    session.loads([])
    _turn(session)

    said = spawned[0].env
    assert said is not None
    first = json.loads(said["OPENCODE_CONFIG_CONTENT"])
    # After whatever the variable already named, so that the flow's is the one loaded.
    assert first["skills"]["paths"] == ["/theirs", str(skill)]
    assert "mcp" not in first
    # Carrying none, the variable is the user's own, as it was.
    again = spawned[1].env or {}
    assert (
        again.get("OPENCODE_CONFIG_CONTENT", os.environ["OPENCODE_CONFIG_CONTENT"])
        == (os.environ["OPENCODE_CONFIG_CONTENT"])
    )
    assert list(work.iterdir()) == []


def _listing(
    monkeypatch: pytest.MonkeyPatch,
    *,
    config: object = None,
    skills: object = None,
    status: int = 0,
) -> list[list[str]]:
    """Answers the CLI's `debug` listings with what is given, and returns what was asked."""
    asked: list[list[str]] = []

    def run(
        _owner: Scripted, _start: Any, argv: list[str], **_said: Any
    ) -> subprocess.CompletedProcess[bytes]:
        asked.append(list(argv))
        said = {"config": config, "skill": skills}[argv[-1]]
        return subprocess.CompletedProcess(argv, status, json.dumps(said).encode(), b"")

    monkeypatch.setattr(Scripted, "runs", run)
    return asked


def test_the_catalog_is_the_cli_s_commands_its_skills_and_a_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _listing(
        monkeypatch,
        config={
            "command": {
                "deploy": {"template": "ship it", "description": "ship\n it"},
                "review": {"template": "mine", "description": "my review"},
            }
        },
        skills=[
            {"name": "deploy", "description": "a skill of the same name"},
            {"name": "tidy", "description": "tidy up"},
            "not a skill",
        ],
    )
    session = _agent().new(tmp_path)

    catalog = session.natives()

    assert [(one.sigil, one.name, one.about, one.how) for one in catalog] == [
        ("/", "init", "guided AGENTS.md setup", "call"),
        ("/", "review", "my review", "call"),
        ("/", "deploy", "ship it", "call"),
        ("/", "tidy", "tidy up", "call"),
        ("@", "", "A file or directory, attached to the turn", "call"),
    ]
    assert [one[-3:] for one in asked] == [
        ["opencode", "debug", "config"],
        ["opencode", "debug", "skill"],
    ]
    session.natives()
    assert len(asked) == 2  # listed once a session


def test_a_home_an_owner_builds_for_a_question_is_closed_once_it_is_answered(
    monkeypatch: pytest.MonkeyPatch, work: Path
) -> None:
    """Where the CLI is started in one at all."""
    agent, owner = _held(work, None)

    def runs(*said: Any, **_more: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(said[1], 0, b"{}", b"")

    monkeypatch.setattr(owner, "runs", runs)
    owned = agent.owned
    assert owned is not None

    def housed(edits: Edits | None = None) -> Housed:
        return owned.houses(edits or Edits())

    monkeypatch.setattr(agent, "housed", housed)

    agent.new(work).natives()

    assert owner.opened
    assert not owner.homes


def test_a_cli_that_cannot_be_asked_has_its_built_ins_and_a_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _listing(monkeypatch, status=1)
    session = _agent().new(tmp_path)

    catalog = session.natives()

    assert [(one.sigil, one.name) for one in catalog] == [
        ("/", "init"),
        ("/", "review"),
        ("@", ""),
    ]
    session.natives()
    assert len(asked) == 4  # asked again, rather than kept short for good


def test_a_native_command_is_run_as_that_command_with_its_arguments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _listing(monkeypatch, config={}, skills=[])
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    heard(agent)

    list(agent.new(tmp_path).stream("/review the last change", native=True))

    (process,) = spawned
    assert option(process.args, "--command") == "review"
    assert process.told == ["the last change"]


def test_a_native_line_attaches_the_files_it_mentions_that_are_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    _listing(monkeypatch, config={}, skills=[])
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    heard(agent)

    said = "look at @a.py, not @b.py (or @c.py?)"
    (tmp_path / "c.py").write_text("y = 2\n")

    list(agent.new(tmp_path).stream(said, native=True))

    (process,) = spawned
    assert "--command" not in process.args
    assert process.args[-4:] == ["--file", "a.py", "--file", "c.py"]
    assert process.told == [said]


@pytest.mark.parametrize(
    ("prompt", "native"),
    [("/review it", False), ("/nothing it", True), ("see @a.py", False)],
)
def test_a_line_that_is_not_native_input_is_sent_as_words(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, prompt: str, *, native: bool
) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    _listing(monkeypatch, config={}, skills=[])
    spawned = spawning(monkeypatch, opening=_TURN)
    agent = _agent()
    heard(agent)

    list(agent.new(tmp_path).stream(prompt, native=native))

    (process,) = spawned
    assert "--command" not in process.args
    assert "--file" not in process.args
    assert process.told == [prompt]


#: The rules of permissions, as a flow says them.
_RULES = {
    "read-only": [("/", "read")],
    "workspace-write": [("/", "read"), (".", "write")],
    "carved": [
        ("/", "read"),
        (".", "write"),
        ("~/.ssh", "none"),
        ("./vendor", "read"),
        ("~/notes", "write"),
    ],
    "nothing else": [("/", "none"), (".", "write")],
    "nothing": [("/", "none")],
    "home": [("/", "read"), ("~", "write")],
    "a file of the home": [("/", "read"), ("~/notes", "write")],
    "everything": [("/", "write")],
}


#: Where opencode keeps what is its own, of every home that it is started in.
_KEEPS = [
    f"~/{one}/opencode" for one in (".config", ".local/share", ".cache", ".local/state")
] + ["~/.opencode"]


def _writes(everywhere: str, *roots: str) -> dict[str, str]:
    """A table of `edit`: what the work comes to, and each root with all beneath it."""
    beneath = {path: "allow" for one in roots for path in (one, f"{one}/*")}
    return {"*": everywhere, **beneath}


def _reads(everywhere: str, *roots: str) -> dict[str, str]:
    """A table of `read`, which asks again beneath each root of what may hold a secret."""
    told = {"*": everywhere}
    for one in ([""] if everywhere == "allow" else []) + [f"{one}/" for one in roots]:
        secret = {"*.env": "ask", "*.env.*": "ask", "*.env.example": "allow"}
        told |= {f"{one}*": "allow"} | {
            f"{one}{name}": how for name, how in secret.items()
        }
    return told | dict.fromkeys(roots, "allow")


def _goes(*roots: str) -> dict[str, str]:
    """A table of `external_directory`: nowhere but to each root."""
    return {"*": "deny", **{f"{one}/*": "allow" for one in roots}}


#: What each permission comes to in opencode's table, of its work, its home and the skill that it
#: is given: as `edit` alone where everything is read, or as all three tables. Recorded from the
#: engine that drew a fence for an agent of no owner, as it last was.
_TOLD: dict[str, dict[str, Any]] = {
    "read-only": {"edit": "deny"},
    "workspace-write": {"edit": _writes("allow", *_KEEPS) | {"../*": "deny"}},
    "carved": {"edit": _writes("allow", "~/notes", *_KEEPS) | {"../*": "deny"}},
    "nothing else": {
        "edit": _writes("allow", *_KEEPS) | {"../*": "deny"},
        "read": _reads("allow", "{skill}", *_KEEPS) | {"../*": "deny"},
        "external_directory": _goes("{work}", "{skill}", *_KEEPS),
    },
    "nothing": {
        "edit": "deny",
        "read": _reads("deny", "{skill}", *_KEEPS),
        "external_directory": _goes("{skill}", *_KEEPS),
    },
    "home": {"edit": "allow"},
    "a file of the home": {"edit": _writes("deny", "~/notes", *_KEEPS)},
    "everything": {"edit": "allow"},
}


@pytest.mark.parametrize("online", [True, False])
@pytest.mark.parametrize("named", _RULES)
def test_an_agent_is_told_the_table_its_permission_comes_to(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    work: Path,
    named: str,
    *,
    online: bool,
) -> None:
    monkeypatch.delenv("OPENCODE_PERMISSION", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    spawned = spawning(monkeypatch, opening=_TURN)
    home = str(Path.home())
    skill = tmp_path / "skills/review"
    skill.mkdir(parents=True)
    given = {"~": home, ".": str(work)}
    rules = [
        (given.get(path[0], path[0]) + path[1:], access)
        for path, access in _RULES[named]
    ]
    whole = named in {"home", "everything"}
    agent, owner = _held(work, rules, online=online, whole=whole, web_search=online)
    agent.loads([Loaded("review", skill)])

    _turn(agent.new(work))

    def at(path: str) -> str:
        """Where a path of a table is, which is of the work where it is of nowhere else."""
        for name, root in (("~", home), ("{work}", str(work)), ("{skill}", str(skill))):
            path = path.replace(name, root, 1) if path.startswith(name) else path
        return path

    def told(tool: str, table: Any) -> Any:
        """A table of a tool's, of the directories of this test alone, each named in full."""
        if isinstance(table, str):
            return table
        names = {at(path): how for path, how in table.items()}
        if tool != "external_directory":
            names = {
                path if path in ("*", "../*") else os.path.normpath(work / path): how
                for path, how in names.items()
            }
        ours = (str(tmp_path), "*", "..")
        return {
            path: how
            for path, how in names.items()
            if path.startswith(ours) and "/hmz." not in path
        }

    table = _permitted(spawned[0].env) or {}
    web = dict.fromkeys(_REACHES, "allow" if online else "deny")
    expected = {"bash": "allow", **web, **_TOLD[named]}
    assert {tool: told(tool, one) for tool, one in table.items()} == {
        tool: told(tool, one) for tool, one in expected.items()
    }
    if "read" in table:
        assert (
            table["external_directory"]["/usr/*"] == "allow"
        )  # what any program reads
    assert "--auto" in spawned[0].args
    assert owner.asked[-1]["session_id"] == "s1"


@pytest.mark.parametrize(
    ("rules", "whole"),
    [
        ([("/", "read"), ("~", "write")], True),
        # Where it works is the home, and that alone is no word of the home.
        ([("/", "read"), (".", "write")], False),
    ],
)
def test_an_agent_that_works_in_the_home_is_told_what_its_permission_comes_to(
    monkeypatch: pytest.MonkeyPatch,
    rules: list[tuple[str, str]],
    *,
    whole: bool,
) -> None:
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    monkeypatch.delenv("OPENCODE_PERMISSION", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    spawned = spawning(monkeypatch, opening=_TURN)
    home = Path.home()
    home.mkdir(exist_ok=True)
    there = [(str(home) if path in ("~", ".") else path, one) for path, one in rules]
    agent, _ = _held(home, there, whole=whole)

    _turn(agent.new(home))

    # Beside the home and what every permission writes, a path of anyone's.
    edit = (_permitted(spawned[0].env) or {})["edit"]
    allows = isinstance(edit, str) or edit.get("*") == "allow"
    assert allows is whole, edit


def test_what_an_owner_s_agent_is_held_to_nothing_by_is_said_as_everything(
    monkeypatch: pytest.MonkeyPatch, work: Path
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent, _ = _held(work, None)

    _turn(agent.new(work))

    assert _permitted(spawned[0].env) == {"edit": "allow", "bash": "allow"}
    assert "--auto" in spawned[0].args


def _declares(at: Path, url: str) -> None:
    """Writes a configuration of a provider of the user's own."""
    at.parent.mkdir(parents=True, exist_ok=True)
    said = {"provider": {"local": {"options": {"baseURL": url}}}}
    at.write_text(json.dumps(said), encoding="utf-8")


def _reached(owner: Scripted) -> list[str]:
    """The hosts its last program was asked to be let reach."""
    return cast("dict[str, Any]", owner.asked[-1].get("needs", {})).get("hosts", [])


def test_a_program_of_an_owner_s_needs_the_host_the_user_has_the_model_at(
    monkeypatch: pytest.MonkeyPatch, work: Path
) -> None:
    spawning(monkeypatch, opening=_TURN)
    _declares(
        Path.home() / ".config/opencode/opencode.json", "https://gw.example:8443/v1"
    )
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    other, others = _held(work, [("/", "read")], online=False, model="other/m1")

    for one in (agent, other):
        _turn(one.new(work))

    assert _reached(owner) == ["gw.example:8443"]
    assert _reached(others) == []


@pytest.mark.parametrize("how", ["file", "text", "config home", "relative", "linked"])
def test_no_host_is_opened_by_a_project_nor_by_a_flow(
    monkeypatch: pytest.MonkeyPatch, work: Path, how: str
) -> None:
    """Whatever names the file, one in the work is for whoever writes there to change."""
    spawning(monkeypatch, opening=_TURN)
    _declares(work / "opencode.json", "https://project.example")
    _declares(work / "opencode/opencode.json", "https://project.example")
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    match how:
        case "file":
            monkeypatch.setenv("OPENCODE_CONFIG", str(work / "opencode.json"))
        case "text":
            text = (work / "opencode.json").read_text(encoding="utf-8")
            agent.env_vars = {"OPENCODE_CONFIG_CONTENT": text}
        case "config home":
            monkeypatch.setenv("XDG_CONFIG_HOME", str(work))
        case "relative":
            monkeypatch.chdir(work)
            monkeypatch.setenv("OPENCODE_CONFIG", "opencode.json")
        case _:
            link = Path.home() / ".config/opencode/opencode.json"
            link.parent.mkdir(parents=True)
            link.symlink_to(work / "opencode.json")

    _turn(agent.new(work))

    assert _reached(owner) == []


@pytest.mark.parametrize(
    ("how", "reached"),
    [
        ("text", []),
        ("config home", []),
        ("empty config home", []),
        ("file", []),
        ("file of the user's variable", []),
        # Which the user has the model at as well.
        ("the same", ["gw.example"]),
    ],
)
def test_no_host_is_opened_that_its_cli_is_configured_away_from(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    work: Path,
    how: str,
    reached: list[str],
) -> None:
    """The user's own, which this CLI never calls, as what overrides it says another."""
    spawning(monkeypatch, opening=_TURN)
    _declares(Path.home() / ".config/opencode/opencode.json", "https://gw.example")
    file = work / "opencode.json"
    _declares(file, "https://other.example")
    _declares(tmp_path / "moved/opencode/opencode.json", "https://other.example")
    agent, owner = _held(work, [("/", "read")], online=False, model="local/m1")
    match how:
        case "text":
            text = file.read_text(encoding="utf-8")
            agent.env_vars = {"OPENCODE_CONFIG_CONTENT": text}
        case "config home":
            agent.env_vars = {"XDG_CONFIG_HOME": str(tmp_path / "moved")}
        case "empty config home":
            agent.env_vars = {"XDG_CONFIG_HOME": str(tmp_path / "empty")}
        case "file":
            agent.env_vars = {"OPENCODE_CONFIG": str(file)}
        case "file of the user's variable":
            monkeypatch.setenv("OPENCODE_CONFIG", str(file))
        case _:
            _declares(file, "https://gw.example/v2")
            agent.env_vars = {"OPENCODE_CONFIG": str(file)}

    _turn(agent.new(work))

    assert _reached(owner) == reached


def test_the_user_s_own_configuration_is_theirs_where_the_work_is_their_home(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spawning(monkeypatch, opening=_TURN)
    _declares(Path.home() / ".config/opencode/opencode.json", "https://gw.example")
    agent, owner = _held(Path.home(), [("/", "read")], online=False, model="local/m1")

    _turn(agent.new(Path.home()))

    assert _reached(owner) == ["gw.example"]


def test_a_config_with_no_table_is_refused_a_fence_only_that_carries() -> None:
    agent = _agent(permission_table=False)
    assert "writes nothing" in agent.refuses(Fence(read=("/",)))
    assert "cuts the network" in agent.refuses(Fence(write=("/",), online=False))
    assert not agent.refuses(Fence(write=("/",)))
    assert not _agent().refuses(Fence(read=("/",), online=False))


@pytest.mark.parametrize(("where", "carried"), [("here", True), ("there", False)])
def test_the_flow_s_skills_are_for_a_cli_of_this_machine(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    work: Path,
    where: str,
    *,
    carried: bool,
) -> None:
    spawned = spawning(monkeypatch, opening=_TURN)
    agent, _ = _held(work, None, where=where)
    agent.loads([Loaded("review", tmp_path / "review")])

    _turn(agent.new(work))

    said = json.loads((spawned[0].env or {}).get("OPENCODE_CONFIG_CONTENT", "{}"))
    paths = said.get("skills", {}).get("paths", [])
    assert paths == ([str(tmp_path / "review")] if carried else [])
