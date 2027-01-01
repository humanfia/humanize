"""mimocode: opencode's driver under the name `mimo`, and the places the two part company.

What is checked is what differs -- the command, the variable its permissions go in and the
third web tool among them, the flag that says nobody is there, a gateway account's model, and
Claude Code's settings left alone under a fence -- each through a turn of a scripted process.
"""

from __future__ import annotations

import errno
import json
import subprocess
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import backends, fence, providers
from hmz.coganchor.owned import Refused
from hmz.harnessdrivers._shared.opencode.opencode_agent import OpencodeAgent
from hmz.harnessdrivers.engine import Failed, Fence, Unserved
from mimo_driver.mimo_agent import (
    MimoCodeAgent,
    MimoCodeAgentConfig,
    MimoCodeSession,
)
from tests.support import standing
from tests.support.coganchor.doubles_u4 import Spawner, fenceable

from ..support import client
from ..support.owner_scripted import Scripted

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


_MODEL = "xiaomi/mimo-v2"


#: What every agent here is made with unless a test says otherwise.
_DEFAULTS: dict[str, Any] = {"model": _MODEL, "effort": ""}


@pytest.fixture
def spawner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Spawner:
    """Every process a turn asks for, scripted rather than started, under a home of its own."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for inherited in (
        "MIMOCODE_PERMISSION",
        "OPENCODE_PERMISSION",
        "MIMO_GATEWAY_MODEL",
        "MIMO_GATEWAY_URL",
        "MIMOCODE_DISABLE_CLAUDE_CODE",
        "MIMOCODE_ENABLE_EXA",
        "MIMOCODE_DB",
        "OPENCODE_DB",
    ):
        monkeypatch.delenv(inherited, raising=False)
    held = Spawner(monkeypatch)
    held.answering(_turn())
    return held


def _mimo(**given: Any) -> MimoCodeAgent:
    return MimoCodeAgent(MimoCodeAgentConfig(**_DEFAULTS | given))


def _turn(session_id: str = "ses-1", **tokens: Any) -> list[dict[str, Any]]:
    """What one plain `mimo run --format json` prints."""
    return [
        {"type": "step_start", "sessionID": session_id, "part": {}},
        {
            "type": "tool_use",
            "sessionID": session_id,
            "part": {"id": "p1", "tool": "read", "state": {"input": {"path": "a.py"}}},
        },
        {
            "type": "text",
            "sessionID": session_id,
            "part": {"id": "p2", "text": "the answer"},
        },
        {"type": "step_finish", "sessionID": session_id, "part": {"tokens": tokens}},
    ]


def _gateway(provider: object) -> dict[str, str]:
    """`hmz.coganchor.providers.environ` for an account made by a gateway way."""
    del provider
    return {"MIMO_GATEWAY_URL": "http://gw"}


def _permitted(env: dict[str, str]) -> dict[str, Any]:
    return json.loads(env["MIMOCODE_PERMISSION"])


def test_it_is_opencode_answering_to_its_own_name(tmp_path: Path) -> None:
    agent = _mimo()
    assert isinstance(agent, OpencodeAgent)
    session = agent.new(tmp_path)
    assert isinstance(session, MimoCodeSession)
    assert session.cwd == str(tmp_path)


def test_a_turn_is_mimo_run_with_the_prompt_on_stdin(
    spawner: Spawner, tmp_path: Path
) -> None:
    session = _mimo(effort="high").new(tmp_path)
    assert session("go") == "the answer"
    proc = spawner.last
    assert proc.args[:2] == ["mimo", "run"]
    assert proc.args[proc.args.index("--dir") + 1] == str(tmp_path)
    assert proc.args[proc.args.index("--model") + 1] == _MODEL
    assert proc.args[proc.args.index("--variant") + 1] == "high"
    assert proc.stdin is not None
    assert proc.stdin.lines == ["go"]


def test_the_next_turn_resumes_the_session_it_was_given(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify the selected session before resuming it."""

    def export(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert argv[-2:] == ["export", "ses-9"]
        return subprocess.CompletedProcess(argv, 0, '{"info":{"id":"ses-9"}}', "")

    monkeypatch.setattr(
        "hmz.harnessdrivers._shared.opencode.opencode_agent.run", export
    )
    spawner.answering(_turn(session_id="ses-9"))
    session = _mimo().new(tmp_path)
    session("one")
    session("two")
    assert "--session" not in spawner.started[0].args
    assert spawner.last.args[-2:] == ["--session", "ses-9"]
    assert session.id == "ses-9"


def test_a_fence_is_its_own_table_and_its_own_flag(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    _mimo(fence=Fence(read=("/",), write=("/",)), web_search=True).new(tmp_path)("go")
    proc = spawner.last
    assert proc.args[-1] == "--dangerously-skip-permissions"
    assert "--auto" not in proc.args
    assert _permitted(proc.environ) == {
        "edit": "allow",
        "bash": "allow",
        "webfetch": "allow",
        "websearch": "allow",
        "codesearch": "allow",
    }
    assert "OPENCODE_PERMISSION" not in (proc.env or {})


def test_a_fence_that_writes_nothing_withholds_the_edit_and_keeps_the_shell(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """MiMo gates its notebook editor independently."""
    monkeypatch.setattr(fence, "enforceable", fenceable)
    _mimo(fence=Fence(read=("/",), online=False)).new(tmp_path)("go")
    proc = spawner.last
    assert proc.args[-1] == "--dangerously-skip-permissions"
    assert _permitted(proc.environ) == {
        "edit": "deny",
        "notebook_edit": "deny",
        "bash": "allow",
        "webfetch": "deny",
        "websearch": "deny",
        "codesearch": "deny",
    }


@pytest.mark.parametrize(
    ("web_search", "told"), [(True, "1"), (False, None), (None, None)]
)
def test_the_web_is_its_search_tools_switched_on_where_it_is_allowed(
    spawner: Spawner, tmp_path: Path, web_search: bool | None, told: str | None
) -> None:
    _mimo(web_search=web_search).new(tmp_path)("go")
    assert spawner.last.environ.get("MIMOCODE_ENABLE_EXA") == told


def test_every_turn_keeps_its_session_in_mimocode_s_own_database(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MIMOCODE_DB", "/elsewhere/mine.db")
    _mimo().new(tmp_path)("go")
    environ = spawner.last.environ
    assert environ["MIMOCODE_DB"] == "mimocode.db"
    assert "OPENCODE_DB" not in (spawner.last.env or {})


def test_no_web_takes_its_code_search_too(spawner: Spawner, tmp_path: Path) -> None:
    _mimo(web_search=False).new(tmp_path)("go")
    proc = spawner.last
    assert _permitted(proc.environ) == dict.fromkeys(
        ("webfetch", "websearch", "codesearch"), "deny"
    )
    assert "--dangerously-skip-permissions" not in proc.args


#: What a turn that keeps mimocode's memory out says of it in its config.
_FORGOTTEN = {"disable_write": True}


#: What a person exported as its config: theirs, with a comment in it, as mimocode reads one.
_THEIRS = '{\n  // theirs\n  "theme": "dark",\n}'


@pytest.mark.parametrize(
    ("supervised", "moved", "resolved", "refused"),
    [
        (True, False, {"memory": _FORGOTTEN}, ""),
        # Refused as the turn's own start would refuse it, not as an answer not had.
        (True, False, {"memory": _FORGOTTEN}, "MIMOCODE_CONFIG_CONTENT is not"),
        # Its managed config, over the run's own.
        (True, False, {"memory": {"disable_write": False}}, r"memory\.disable_write"),
        (True, False, None, "did not say"),
        # Nothing here keeps its sessions where the run does, nor so its memory; nor where
        # its directories are moved from the ones its sessions are kept from.
        (False, False, {"memory": _FORGOTTEN}, "where the run keeps its sessions"),
        (True, True, {"memory": _FORGOTTEN}, "MIMOCODE_HOME"),
    ],
)
def test_a_turn_that_keeps_memory_out_keeps_it_with_the_runs_sessions_or_is_refused(
    spawner: Spawner,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    supervised: bool,
    moved: bool,
    resolved: dict[str, Any] | None,
    refused: str,
) -> None:
    unstarted = refused.startswith("MIMOCODE_CONFIG_CONTENT")
    if not unstarted:
        # What its `debug config` resolves, which a supervised process asks the controller
        # for; left as it is where the config cannot be started with at all.
        def debug(_self: MimoCodeSession, what: str, *, strict: bool) -> object:
            del what, strict
            return resolved

        monkeypatch.setattr(MimoCodeSession, "_debug", debug)
    monkeypatch.setattr(
        "hmz.coganchor.providers.redirect.supervises", lambda: supervised
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    if moved:
        monkeypatch.setenv("MIMOCODE_HOME", str(tmp_path / "mimocode"))
    else:
        monkeypatch.delenv("MIMOCODE_HOME", raising=False)
    # What the run's own memory setting is laid over may not stand in for a value that
    # could not be written.
    exported = '{"memory": {"disable_write": NaN}}' if unstarted else _THEIRS
    monkeypatch.setenv("MIMOCODE_CONFIG_CONTENT", exported)
    agent = _mimo(memory=False)
    agent.keeps = tmp_path / "run"
    session = agent.new(tmp_path)

    if refused:
        with pytest.raises(
            ValueError if unstarted else (Failed, ValueError), match=refused
        ):
            session("go")
        assert not spawner.started
        return
    session("go")
    configured = json.loads(spawner.last.environ["MIMOCODE_CONFIG_CONTENT"])
    assert configured == {"theme": "dark", "memory": _FORGOTTEN}
    launch = agent.spawned(["mimo"])
    assert launch.cred is not None
    # Its memory, and Claude Code's that it would index, each an empty one of the run's.
    for theirs, ours in (
        (tmp_path / "data/mimocode/memory", "memory"),
        (tmp_path / "home/.claude/projects", ".claude/projects"),
    ):
        assert [str(theirs), str(tmp_path / "run/mimo" / ours)] in launch.cred["keep"]


def test_an_agent_nobody_fenced_is_told_nothing(
    spawner: Spawner, tmp_path: Path
) -> None:
    _mimo().new(tmp_path)("go")
    proc = spawner.last
    assert "MIMOCODE_PERMISSION" not in proc.environ
    assert "--dangerously-skip-permissions" not in proc.args


@pytest.mark.parametrize(
    ("model", "served"),
    [
        ("mimo-v2-pro", "mimo-v2-pro"),
        ("humanize/mimo-v2-pro", "mimo-v2-pro"),
        ("anthropic/claude-x", "anthropic/claude-x"),
    ],
)
def test_a_gateway_account_asks_for_its_model_under_the_gateway(
    spawner: Spawner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    served: str,
) -> None:
    monkeypatch.setattr(providers, "environ", _gateway)
    _mimo(model=model).new(tmp_path)("go")
    proc = spawner.last
    assert proc.args[proc.args.index("--model") + 1] == f"humanize/{served}"
    assert proc.environ["MIMO_GATEWAY_MODEL"] == served
    assert proc.environ["MIMO_GATEWAY_URL"] == "http://gw"


def test_any_other_account_names_its_model_as_it_is(
    spawner: Spawner, tmp_path: Path
) -> None:
    _mimo(model="humanize/x").new(tmp_path)("go")
    proc = spawner.last
    assert proc.args[proc.args.index("--model") + 1] == "humanize/x"
    assert "MIMO_GATEWAY_MODEL" not in proc.environ


@pytest.mark.parametrize(("reads_home", "told"), [(False, "1"), (True, None)])
def test_a_fence_that_keeps_the_home_leaves_claude_codes_settings_alone(
    spawner: Spawner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reads_home: bool,
    told: str | None,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    work = tmp_path / "work"
    work.mkdir()
    read = ("/",) if reads_home else (str(work),)
    _mimo(fence=Fence(read=read, write=(str(work),))).new(work)("go")
    assert spawner.last.environ.get("MIMOCODE_DISABLE_CLAUDE_CODE") == told


def test_a_turn_reads_its_events_and_cost(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(
        _turn(input=10, output=3, reasoning=2, cache={"read": 4, "write": 1})
    )
    events = list(_mimo().new(tmp_path).stream("go"))
    assert [(one.kind, one.text) for one in events[:-1]] == [
        ("tool", "read a.py"),
        ("text", "the answer"),
    ]
    assert events[-1].tokens == {_MODEL: 20}
    assert dict(events[-1].spent) == {
        "input": 10,
        "output": 3,
        "reasoning": 2,
        "cache_read": 4,
        "cache_write": 1,
    }


def test_an_error_line_fails_the_turn(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(
        [{"type": "error", "sessionID": "s", "error": {"name": "the model refused"}}]
    )
    with pytest.raises(Failed, match="the model refused"):
        _mimo().new(tmp_path)("go")


def test_the_catalog_is_mimo_s_built_ins_listed_by_mimo_itself(
    monkeypatch: pytest.MonkeyPatch, spawner: Spawner, tmp_path: Path
) -> None:
    del spawner
    asked: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del kwargs
        asked.append(list(argv))
        said = {"command": {"ship": {"description": "ship it"}}}
        return subprocess.CompletedProcess(argv, 0, json.dumps(said), "")

    monkeypatch.setattr(subprocess, "run", run)

    catalog = _mimo().new(tmp_path).natives()

    assert [one.name for one in catalog if one.sigil == "/"] == [
        "init",
        "review",
        "dream",
        "distill",
        "goal",
        "rebuild",
        "ship",
    ]
    assert [one[-3:] for one in asked] == [
        ["mimo", "debug", "config"],
        ["mimo", "debug", "skill"],
    ]


def test_a_launcher_that_never_fetched_its_binary_is_not_installed() -> None:
    said = (
        "Downloading mimo 0.1.18 (mimocode-linux-arm64) from FDS…\n"
        "Failed to install MiMoCode binary (mimocode-linux-arm64) from FDS: EACCES: "
        "permission denied, mkdir '/usr/lib/node_modules/@mimo-ai/cli/vendor'\n"
    )

    assert backends.trouble("mimo", said, status=1) == "missing"


def _owned(
    tmp_path: Path, *rules: tuple[str, str], memory: bool = False, **where: Any
) -> tuple[MimoCodeAgent, Scripted]:
    """One whose owner starts its CLI, held to those rules, and that owner."""
    data = tmp_path / "home/.local/share/mimocode"
    owner = Scripted(tmp_path / "given", data)
    agent = _mimo(memory=memory)
    agent.owned = owner.session(str(tmp_path), list(rules), **where)
    return agent, owner


@pytest.mark.parametrize("data", ["", "elsewhere"])
def test_an_owner_is_asked_to_keep_its_memory_apart(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, data: str
) -> None:
    """Of every process of such a turn, wherever a flow has its data."""

    def debug(_self: MimoCodeSession, what: str, *, strict: bool) -> object:
        del what, strict
        return {"memory": _FORGOTTEN}

    monkeypatch.setattr(MimoCodeSession, "_debug", debug)
    monkeypatch.delenv("MIMOCODE_HOME", raising=False)
    kept = tmp_path / "run/mimo"
    agent, owner = _owned(
        tmp_path, (str(tmp_path), "write"), kept=str(kept), answers=True
    )
    agent.keeps = tmp_path / "run"
    if data:
        agent.env_vars = {"XDG_DATA_HOME": str(tmp_path / data)}
    agent.new(tmp_path)("go")

    (asked,) = owner.asked
    pairs = {tuple(one) for one in asked["answered"]}
    homes = [tmp_path / "home/.local/share"]
    homes += [tmp_path / data] if data else []
    for home in homes:
        assert (str(home / "mimocode/memory"), str(kept / "memory")) in pairs
    indexed = str(tmp_path / "home/.claude/projects")
    assert (indexed, str(kept / ".claude/projects")) in pairs
    said = json.loads(spawner.last.environ["MIMOCODE_CONFIG_CONTENT"])
    assert said["memory"] == _FORGOTTEN


@pytest.mark.parametrize(
    ("keeps", "kept", "answers", "moved", "why"),
    [
        (False, "run/mimo", True, False, "where the run keeps its sessions"),
        (True, "run/mimo", False, False, "where the run keeps its sessions"),
        # A run that keeps no conversations: its CLI has the user's own home.
        (True, "home", True, False, "where the run keeps its sessions"),
        (True, "run/mimo", True, True, "MIMOCODE_HOME"),
    ],
)
def test_memory_no_owner_can_keep_apart_is_refused(
    spawner: Spawner,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    keeps: bool,
    kept: str,
    answers: bool,
    moved: bool,
    why: str,
) -> None:
    monkeypatch.delenv("MIMOCODE_HOME", raising=False)
    agent, _ = _owned(
        tmp_path,
        (str(tmp_path), "write"),
        kept=str(tmp_path / kept),
        answers=answers,
    )
    if keeps:
        agent.keeps = tmp_path / "run"
    if moved:
        agent.env_vars = {"MIMOCODE_HOME": str(tmp_path / "moved")}
    with pytest.raises(Unserved, match=why):
        agent.new(tmp_path)("go")
    assert not spawner.started


def test_a_config_an_owner_refuses_to_ask_for_refuses_the_turn_as_it_does(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With the kind it gave, which says what may be done about it."""
    monkeypatch.delenv("MIMOCODE_HOME", raising=False)
    agent, owner = _owned(
        tmp_path,
        (str(tmp_path), "write"),
        kept=str(tmp_path / "run/mimo"),
        answers=True,
    )
    agent.keeps = tmp_path / "run"
    refused = Refused(errno.EACCES, "no fence can hold it")
    refused.kind = "HarnessSandboxed"

    def refuses(*_said: Any, **_more: Any) -> Any:
        raise refused

    monkeypatch.setattr(owner, "runs", refuses)
    with pytest.raises(Refused, match="no fence can hold it") as raised:
        agent.new(tmp_path)("go")
    assert raised.value.kind == "HarnessSandboxed"
    assert not spawner.started


@pytest.mark.parametrize(("reads", "told"), [(False, "1"), (True, None)])
def test_an_owner_s_permission_says_whether_claude_s_settings_are_left_alone(
    spawner: Spawner, tmp_path: Path, reads: bool, told: str | None
) -> None:
    home = [(str(tmp_path / "home"), "read")] if reads else []
    rules = (*home, (str(tmp_path / "work"), "write"))
    agent, _ = _owned(tmp_path, *rules, memory=True)
    agent.new(tmp_path)("go")
    assert spawner.last.environ.get("MIMOCODE_DISABLE_CLAUDE_CODE") == told
