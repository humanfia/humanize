"""Cursor Agent: the id a turn asks for, the command it runs, and the NDJSON read back.

Every turn is one `cursor-agent --print`, so a turn here is one scripted process: what the
driver asked to run is read off it, and what it printed is read back as the turn's events.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from cursor_agent_driver import (
    PROFILE,
    CursorAgentDriver,
)
from cursor_agent_driver import (
    agent as agent_module,
)
from cursor_agent_driver.agent import (
    GROK_EFFORTS,
    CursorAgent,
    CursorAgentConfig,
    CursorSession,
    effort_flag,
    grok_backed,
    spelled,
)
from hmz.coganchor import fence, models, nous
from hmz.coganchor.agents import (
    KEEPING,
    Failed,
    ReflectiveTool,
    Unfenced,
    Unrecoverable,
    Unserved,
)
from hmz.coganchor.agents.skills import Loaded
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.model.accounts import Model
from hmz.harnessdrivers import CanAdopt, CanReadTraces, CanTally, HarnessDriver
from tests.support import standing
from tests.support.coganchor.doubles_core import Run
from tests.support.coganchor.doubles_u4 import Spawner, fenceable, offering
from tests.support.homes import setting

from ..support import client

if TYPE_CHECKING:
    from tests.support.coganchor.doubles_u4 import Process


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


#: What `cursor-agent --list-models` last said this account runs.
_ACCOUNT = (
    "composer-2.5",
    "composer-2.5-fast",
    "gpt-5.2",
    "gpt-5.2-low",
    "gpt-5.2-high",
    "gpt-5.2-xhigh",
    "auto",
)


#: What every agent here is made with unless a test says otherwise.
_DEFAULTS: dict[str, Any] = {"model": "gpt-5.2", "effort": ""}


@pytest.fixture
def spawner(monkeypatch: pytest.MonkeyPatch) -> Spawner:
    """Every process a turn asks for, scripted rather than started."""
    return Spawner(monkeypatch)


@pytest.fixture(autouse=True)
def _catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    """The account's catalogue, as Humanize last kept it."""
    monkeypatch.setattr(
        models, "offered", offering(*(Model(name=one, efforts=()) for one in _ACCOUNT))
    )


@pytest.fixture(autouse=True)
def _cursors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cursor's own `cursor-agent`, whatever this machine has on PATH, unless a test says."""

    def cursors(found: str | None = None) -> bool:
        del found
        return False

    monkeypatch.setattr(agent_module, "grok_backed", cursors)


@pytest.fixture
def grok(monkeypatch: pytest.MonkeyPatch) -> None:
    """Grok Build's `cursor-agent`, as its installer and `--channel grok` leave it."""

    def groks(found: str | None = None) -> bool:
        del found
        return True

    monkeypatch.setattr(agent_module, "grok_backed", groks)


def _cursor(**given: Any) -> CursorAgent:
    return CursorAgent(CursorAgentConfig(**_DEFAULTS | given))


def _fenced(at: Path) -> Fence:
    """A fence writing the workspace, which every flow's agent is held to."""
    return Fence.of(rules=[(".", "write")], online=True, workdir=str(at), home=str(at))


def _turn(
    session_id: str = "chat-1", result: str = "done", **usage: int
) -> list[dict[str, Any]]:
    """What one plain turn prints: the chat named, a word, a read, and the result."""
    return [
        {"type": "system", "subtype": "init", "session_id": session_id},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}},
        {
            "type": "tool_call",
            "subtype": "started",
            "call_id": "c1",
            "tool_call": {"readToolCall": {"args": {"path": "src/x.py"}}},
        },
        {"type": "result", "subtype": "success", "result": result, "usage": usage},
    ]


@pytest.mark.parametrize(
    ("model", "effort", "fast", "listed", "expected"),
    [
        ("gpt-5.2", "low", False, _ACCOUNT, "gpt-5.2-low"),
        ("gpt-5.2-low", "high", False, _ACCOUNT, "gpt-5.2-low"),
        ("claude-x[context=1m]", "high", True, _ACCOUNT, "claude-x[context=1m]"),
        ("composer-2.5", "", True, _ACCOUNT, "composer-2.5-fast"),
        ("composer-2.5-fast", "", True, _ACCOUNT, "composer-2.5-fast"),
        ("composer-2.5", "", False, _ACCOUNT, "composer-2.5"),
        ("vendor/model-id", "", False, (), "vendor/model-id"),
        ("gpt-5.2", "medium", False, (), "gpt-5.2-medium"),
        ("gpt-5.9", "medium", False, _ACCOUNT, "gpt-5.9-medium"),
    ],
)
def test_spelled_writes_the_rung_and_the_tier_into_the_id(
    model: str, effort: str, fast: bool, listed: tuple[str, ...], expected: str
) -> None:
    assert spelled(model, effort, fast=fast, listed=listed) == expected


@pytest.mark.parametrize(
    ("model", "effort", "fast", "match"),
    [
        (
            "gpt-5.2",
            "medium",
            False,
            r"lists no gpt-5.2-medium.*gpt-5.2-low, gpt-5.2-high",
        ),
        ("gpt-5.2", "", True, r"lists no gpt-5.2-fast"),
        ("auto", "low", False, r"itself alone"),
    ],
)
def test_spelled_refuses_an_id_the_account_does_not_list(
    model: str, effort: str, fast: bool, match: str
) -> None:
    with pytest.raises(Unserved, match=match):
        spelled(model, effort, fast=fast, listed=_ACCOUNT)


def test_an_agent_at_a_rung_the_account_lacks_is_refused_where_it_is_made() -> None:
    with pytest.raises(Unserved, match=r"lists no gpt-5\.2-medium"):
        _cursor(effort="medium")
    assert isinstance(_cursor(effort="low"), CursorAgent)
    assert isinstance(_cursor(model="composer-2.5", service_tier="fast"), CursorAgent)


@pytest.mark.parametrize(
    ("given", "error", "match"),
    [
        ({"web_search": False}, Unserved, "no way of being told"),
        ({"service_tier": "flex"}, ValueError, "flex"),
    ],
)
def test_settings_it_cannot_express_are_refused(
    given: dict[str, Any], error: type[Exception], match: str
) -> None:
    with pytest.raises(error, match=match):
        _cursor(**given)


def test_a_blank_extra_root_is_refused_in_the_config() -> None:
    with pytest.raises(ValueError, match="add_dirs"):
        CursorAgentConfig(model="gpt-5.2", effort="", add_dirs=("  ",))


def test_a_fence_that_cuts_the_network_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    with pytest.raises(Unfenced, match="grant it network=True"):
        _cursor(fence=Fence(read=("/",), write=("/tmp",), online=False))


def test_a_fence_is_widened_by_where_cursor_keeps_its_sign_in(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "configs"))
    monkeypatch.setattr(fence, "enforceable", fenceable)
    held: list[Fence] = []

    def inside(argv: Any, fence: Fence, *, sandbox: str = "") -> Any:
        del sandbox
        held.append(fence)
        return argv

    monkeypatch.setattr(fence, "inside", inside)
    spawner.answering(_turn())

    _cursor(fence=_fenced(tmp_path)).new(tmp_path)("go")

    assert str(tmp_path / "configs" / "cursor") in held[0].write


def test_a_turn_runs_print_with_the_prompt_after_the_flags(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    _cursor().new(tmp_path)("-v is a prompt")
    proc = spawner.last
    assert proc.args == [
        "cursor-agent",
        "--print",
        "--output-format",
        "stream-json",
        "--model",
        "gpt-5.2",
        "--workspace",
        str(tmp_path),
        "--trust",
        "--",
        "-v is a prompt",
    ]
    assert proc.cwd == str(tmp_path)
    assert proc.stdin is None


@pytest.mark.parametrize(
    ("rules", "flags"),
    [
        (None, []),
        ([(".", "read")], ["--force", "--sandbox", "disabled"]),
        ([(".", "write")], ["--force", "--sandbox", "disabled"]),
    ],
)
def test_a_fenced_turn_is_asked_nothing_and_an_unfenced_one_is_told_nothing(
    monkeypatch: pytest.MonkeyPatch,
    spawner: Spawner,
    tmp_path: Path,
    rules: list[tuple[str, str]] | None,
    flags: list[str],
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    held = (
        None
        if rules is None
        else Fence.of(
            rules=rules, online=True, workdir=str(tmp_path), home=str(tmp_path)
        )
    )
    spawner.answering(_turn())
    _cursor(fence=held).new(tmp_path)("go")
    argv = spawner.last.args
    at = argv.index(str(tmp_path)) + 1
    assert argv[at : argv.index("--trust")] == flags
    assert "--mode" not in argv


@pytest.mark.parametrize(
    ("said", "named"),
    [
        (
            (
                "Error: Your team administrator has disabled the 'Run Everything' option.\n"
                "Please run without '--force' to approve commands individually, or contact "
                "your administrator to enable this feature."
            ),
            "Run Everything",
        ),
        (
            (
                "Error: Your team administrator has disabled headless Cursor CLI usage.\n"
                "Please run without '--print' or '-p' to use Cursor Agent interactively, or "
                "contact your administrator to enable this feature."
            ),
            "headless use",
        ),
    ],
)
def test_a_turn_its_team_admin_forbids_fails_for_good_naming_the_setting(
    monkeypatch: pytest.MonkeyPatch,
    spawner: Spawner,
    tmp_path: Path,
    said: str,
    named: str,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    held = Fence.of(
        rules=[(".", "write")], online=True, workdir=str(tmp_path), home=str(tmp_path)
    )
    spawner.answering([], err=said, code=1)

    with pytest.raises(Unrecoverable, match=named) as failed:
        _cursor(fence=held).new(tmp_path)("go")

    assert "cursor-agent: this Cursor team's admin" in str(failed.value)
    assert "run without" not in str(failed.value)


def test_its_own_settings_reach_the_command_line(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    _cursor(
        effort="low",
        trust=False,
        partial_output=True,
        approve_mcps=True,
        add_dirs=("/one", "/two"),
    ).new(tmp_path)("go")
    argv = spawner.last.args
    assert argv[argv.index("--model") + 1] == "gpt-5.2-low"
    assert "--trust" not in argv
    assert "--stream-partial-output" in argv
    assert "--approve-mcps" in argv
    assert argv[argv.index("--approve-mcps") + 1 :][:4] == [
        "--add-dir",
        "/one",
        "--add-dir",
        "/two",
    ]


def test_the_faster_service_is_the_fast_id(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(_turn())
    _cursor(model="composer-2.5", service_tier="fast").new(tmp_path)("go")
    argv = spawner.last.args
    assert argv[argv.index("--model") + 1] == "composer-2.5-fast"


def test_a_turn_reads_its_events_and_cost(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(
        _turn(
            result="the answer",
            inputTokens=100,
            outputTokens=20,
            cacheReadTokens=5,
            cacheWriteTokens=3,
        )
    )
    session = _cursor().new(tmp_path)
    events = list(session.stream("go"))
    said = [(one.kind, one.text) for one in events]
    assert ("text", "hi") in said
    assert ("tool", "read src/x.py") in said
    result = events[-1]
    assert (result.kind, result.text) == ("result", "the answer")
    assert result.tokens == {"gpt-5.2": 128}
    assert dict(result.spent) == {
        "input": 100,
        "output": 20,
        "cache_read": 5,
        "cache_write": 3,
    }
    assert session.id == "chat-1"
    assert session.spent().total == 128


def test_a_turn_that_said_nothing_about_tokens_costs_nothing(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    events = list(_cursor().new(tmp_path).stream("go"))
    assert events[-1].tokens == {}
    assert events[-1].spent.total == 0


def test_the_next_turn_resumes_the_chat_the_first_named(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn(session_id="chat-7"))
    session = _cursor().new(tmp_path)
    session("one")
    session("two")
    first, second = spawner.started
    assert not any(one.startswith("--resume") for one in first.args)
    assert "--resume=chat-7" in second.args
    assert second.args[-2:] == ["--", "two"]


def test_an_agent_of_its_own_is_a_subagent_bracketed_by_its_call(
    spawner: Spawner, tmp_path: Path
) -> None:
    task = {"taskToolCall": {"args": {"description": "read the tests"}}}
    spawner.answering(
        [
            {"type": "system", "session_id": "chat-1"},
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "t",
                "tool_call": task,
            },
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "t",
                "tool_call": task,
            },
            {
                "type": "tool_call",
                "subtype": "completed",
                "call_id": "t",
                "tool_call": task,
            },
            {"type": "result", "subtype": "success", "result": "ok"},
        ]
    )
    events = list(_cursor().new(tmp_path).stream("go"))
    fleet = [
        (one.kind, one.text, one.whose) for one in events if "subagent" in one.kind
    ]
    assert fleet == [
        ("subagent", "task read the tests", "t"),
        ("subagent-ends", "task read the tests", "t"),
    ]


def test_pieces_asked_for_are_not_said_again_when_gathered(
    spawner: Spawner, tmp_path: Path
) -> None:
    def says(text: str) -> dict[str, Any]:
        return {
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": text}]},
        }

    spawner.answering(
        [
            {"type": "system", "session_id": "chat-1"},
            says("a"),
            says("\n\n"),
            says("b"),
            says("a\n\nb"),
            {"type": "result", "subtype": "success", "result": "a\n\nb"},
        ]
    )
    events = list(_cursor(partial_output=True).new(tmp_path).stream("go"))
    assert [one.text for one in events if one.kind == "text"] == ["a", "b"]
    assert events[-1].text == "a\n\nb"


def test_noise_and_stderr_are_not_events(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering(["not json", *_turn()], err="a warning")
    kinds = [one.kind for one in _cursor().new(tmp_path).stream("go")]
    assert kinds.count("text") == 1
    assert kinds[-1] == "result"


@pytest.mark.timeout(10)
def test_json_that_is_not_an_event_does_not_hang_the_turn(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(["[1, 2]", '"a string"', *_turn()])
    assert _cursor().new(tmp_path)("go") == "done"


@pytest.mark.parametrize(
    ("lines", "code", "match"),
    [
        (
            [
                {"type": "system", "session_id": "c"},
                {
                    "type": "result",
                    "subtype": "error",
                    "is_error": True,
                    "result": "no",
                },
            ],
            0,
            "no",
        ),
        (
            [{"type": "system", "session_id": "c"}, {"type": "result", "subtype": "x"}],
            0,
            "x",
        ),
        ([], 0, "said nothing at all"),
        (_turn(), 3, "exit status 3"),
    ],
)
def test_a_failed_turn_raises_and_leaves_the_session_unopened(
    spawner: Spawner,
    tmp_path: Path,
    lines: list[dict[str, Any]],
    code: int,
    match: str,
) -> None:
    spawner.answering(lines, code=code)
    session = _cursor().new(tmp_path)
    with pytest.raises(Failed, match=match) as failed:
        session("go")
    assert failed.value.returncode != 0
    # Going by whatever its first line named it, if anything did, and not opened.
    said = next((one["session_id"] for one in lines if one["type"] == "system"), None)
    assert session.named == said
    with pytest.raises(RuntimeError, match="has not run a turn"):
        _ = session.id
    assert session("go", suppress=True) == ""


def test_a_chat_cursor_names_is_the_runs_though_its_turn_fails(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    setting(KEEPING, value=False)
    spawner.answering([{"type": "system", "session_id": "c"}], err="no credit", code=1)
    agent = _cursor()
    agent.epic = run = Run(tmp_path)
    session = agent.new(tmp_path)

    with pytest.raises(Failed):
        session("go")

    # Named on its first line, read on a thread of its own while the turn waits on what
    # comes next, which is nothing: the run's all the same, and what the session goes by,
    # though it is not opened.
    assert run.said == [("c", "")]
    assert agent.opened == []
    assert session.named == "c"


def test_a_turn_naming_no_chat_is_refused(spawner: Spawner, tmp_path: Path) -> None:
    spawner.answering([{"type": "result", "subtype": "success", "result": "ok"}])
    with pytest.raises(ValueError, match="named no chat"):
        _cursor().new(tmp_path)("go")


def test_new_opens_a_cursor_session_where_it_is_told(tmp_path: Path) -> None:
    session = _cursor().new(tmp_path)
    assert isinstance(session, CursorSession)
    assert session.cwd == str(tmp_path)


def test_a_turn_starts_in_a_virtual_home_carrying_the_flows_skills(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "cursor"
    (real / "skills" / "mine").mkdir(parents=True)
    monkeypatch.setenv("CURSOR_CONFIG_DIR", str(real))
    skill = tmp_path / "flow" / "review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: review\n---\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    seen: list[list[str]] = []

    def script(proc: Process) -> None:
        # What is in the home as the turn runs, which goes once it is over.
        env = proc.env or {}
        seen.append(
            sorted(
                one.name for one in Path(env["CURSOR_CONFIG_DIR"], "skills").iterdir()
            )
        )
        proc.say(*_turn())
        proc.exit(0)

    spawner.script = script
    agent = _cursor()
    agent.loads([Loaded("review", skill)])

    agent.new(work)("go")

    assert seen == [["mine", "review"]]
    assert sorted(one.name for one in (real / "skills").iterdir()) == ["mine"]
    assert list(work.iterdir()) == []
    assert not Path((spawner.last.env or {})["CURSOR_CONFIG_DIR"]).exists()


def test_reconfiguring_onto_another_rung_moves_the_id(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    agent = _cursor()
    agent.reconfigure(replace(agent.config, effort="xhigh"))
    agent.new(tmp_path)("go")
    argv = spawner.last.args
    assert argv[argv.index("--model") + 1] == "gpt-5.2-xhigh"


def test_the_flows_tools_are_a_user_level_server_in_the_virtual_home(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "cursor"
    real.mkdir()
    theirs = {"mcpServers": {"mine": {"command": "mine"}}}
    (real / "mcp.json").write_text(json.dumps(theirs), encoding="utf-8")
    monkeypatch.setenv("CURSOR_CONFIG_DIR", str(real))
    monkeypatch.setattr(fence, "enforceable", fenceable)
    seen: list[dict[str, Any]] = []

    def script(proc: Process) -> None:
        at = Path((proc.env or {})["CURSOR_CONFIG_DIR"], "mcp.json")
        seen.append(json.loads(at.read_text(encoding="utf-8")))
        proc.say(*_turn())
        proc.exit(0)

    spawner.script = script
    session = _cursor(fence=_fenced(tmp_path)).new(tmp_path)
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])

    session("go")
    session.offers(None)
    session("again")

    servers = seen[0]["mcpServers"]
    assert sorted(servers) == ["humanize", "mine"]
    assert [servers["humanize"]["command"], *servers["humanize"]["args"]] == [
        "coganchor",
        "internal",
        "tools",
    ]
    assert seen[1] == theirs
    assert json.loads((real / "mcp.json").read_text(encoding="utf-8")) == theirs
    assert "--approve-mcps" not in spawner.last.args


def test_a_user_mcp_json_that_is_not_json_refuses_a_turn_offering_tools(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "cursor"
    real.mkdir()
    (real / "mcp.json").write_text("{ // mine\n}", encoding="utf-8")
    monkeypatch.setenv("CURSOR_CONFIG_DIR", str(real))
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawner.answering(_turn())
    session = _cursor(fence=_fenced(tmp_path)).new(tmp_path)
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])

    with pytest.raises(Unrecoverable, match=r"mcp\.json"):
        session("go")

    assert (real / "mcp.json").read_text(encoding="utf-8") == "{ // mine\n}"


def test_an_agent_held_to_no_fence_is_refused_the_flows_tools(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    session = _cursor().new(tmp_path)

    with pytest.raises(Unserved, match="--force"):
        session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])
    session.offers(None)  # taking back nothing is no tool to refuse

    session("go")
    assert "--approve-mcps" not in spawner.last.args


def test_a_fence_taken_away_after_tools_were_offered_refuses_the_turn(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    spawner.answering(_turn())
    agent = _cursor(fence=_fenced(tmp_path))
    session = agent.new(tmp_path)
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])
    agent.reconfigure(replace(agent.config, fence=None))

    with pytest.raises(Unserved, match="--force"):
        session("go")


# --- the driver --------------------------------------------------------------------------------


def test_the_driver_is_cursor_agent_by_both_its_names() -> None:
    driver = CursorAgentDriver()
    assert isinstance(driver, HarnessDriver)
    assert (driver.agent, driver.config) == (CursorAgent, CursorAgentConfig)
    assert driver.profile.name == "cursor-agent"
    assert driver.profile.aliases == ("cursor-agent", "cursor-cli")


def test_the_driver_keeps_its_state_here_and_reads_no_traces() -> None:
    driver = CursorAgentDriver()
    assert driver.mirroring().state_paths == (
        "~/.cursor",
        "~/.local/share/cursor-agent",
        "~/.grok",
    )
    assert not isinstance(driver, CanReadTraces | CanAdopt | CanTally)


def test_a_cursor_agent_that_is_grok_builds_names_its_first_run_stores_before_they_are_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_module, "grok_backed", grok_backed)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("GROK_HOME", raising=False)
    grok = tmp_path / ".grok"
    backed = grok / "downloads" / "agent-host-1"
    backed.parent.mkdir(parents=True)
    backed.write_text("")
    elsewhere = tmp_path / "opt" / "cursor-agent"
    programs = CursorAgentDriver().mirroring().programs
    assert programs is not None

    assert str(grok / "bin") in programs(str(backed), ())
    assert str(grok / "bin") not in programs(str(elsewhere), ())
    assert str(grok / "downloads") in programs(str(elsewhere), ())


def test_ask_cursor_offers_the_rungs_its_list_spells() -> None:
    said = (
        "Available models\n"
        "\n"
        "\x1b[1mauto\x1b[0m - Auto (current)\n"
        "gpt-5.2 - GPT-5.2\n"
        "gpt-5.2-low - GPT-5.2 Low\n"
        "gpt-5.2-xhigh - GPT-5.2 Extra High\n"
        "gpt-5-low-fast - GPT-5 Low Fast\n"
        "gpt-5-extra-high (default)\n"
        "composer-2.5\n"
        "Tip: use --model to choose one\n"
    )
    asked: list[list[str]] = []

    def run(argv: list[str]) -> str:
        asked.append(argv)
        return said

    listing = CursorAgentDriver().listing()
    assert listing.advisory == ()
    assert tuple(listing.read(PROFILE, run)) == (
        Model("auto", ()),
        Model("gpt-5.2", ("xhigh", "low")),
        Model("gpt-5.2-low", ("low",)),
        Model("gpt-5.2-xhigh", ("xhigh",)),
        Model("gpt-5-low-fast", ("low",)),
        Model("gpt-5-extra-high", ("extra-high",)),
        Model("composer-2.5", ()),
    )
    assert asked == [["--list-models"]]


#: What Grok Build's `cursor-agent --list-models` printed for a signed-in account, grok 2.0.13.
_GROK_LISTS = (
    "You are logged in with cursor.com.\n"
    "\n"
    "Default model: gemini-4-neon\n"
    "\n"
    "- not a model: unindented\n"
    "Available models:\n"
    "  - auto-smart\n"
    "  - composer-2.5\n"
    "  * gemini-4-neon (default)\n"
    "  - gpt-5.2\n"
)


def test_grok_backed_is_where_cursor_agent_resolves_into_grok_builds_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = tmp_path / ".grok/downloads/agent-host-2.0.13-macos-aarch64"
    host.parent.mkdir(parents=True)
    host.write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    linked = bin_dir / "cursor-agent"
    linked.symlink_to(host)
    cursor = tmp_path / "share/cursor-agent/versions/2026.12.04-3564be9/cursor-agent"
    cursor.parent.mkdir(parents=True)
    cursor.write_text("")
    assert grok_backed(str(linked))
    assert not grok_backed(str(cursor))
    monkeypatch.setattr(agent_module.shutil, "which", _nowhere)
    assert not grok_backed()


@pytest.mark.parametrize(
    ("model", "effort", "fast", "expected", "flags"),
    [
        ("gpt-5.2", "medium", False, "gpt-5.2", ("--effort", "medium")),
        ("gpt-5.2", "extra-high", False, "gpt-5.2", ("--effort", "xhigh")),
        ("gpt-5.2", "", False, "gpt-5.2", ()),
        ("gpt-5.2-low", "high", False, "gpt-5.2-low", ()),
        ("composer-2.5", "", True, "composer-2.5[fast=true]", ()),
        ("composer-2.5-fast", "", True, "composer-2.5-fast", ()),
        ("claude-x[context=1m]", "high", True, "claude-x[context=1m]", ()),
    ],
)
def test_grok_builds_is_asked_for_the_rung_with_effort_and_the_tier_in_a_bracket(
    model: str, effort: str, fast: bool, expected: str, flags: tuple[str, ...]
) -> None:
    # The account's list names none of these ids, and nothing is refused for that.
    assert spelled(model, effort, fast=fast, listed=_ACCOUNT, grok=True) == expected
    assert effort_flag(model, effort, grok=True) == flags
    assert effort_flag(model, effort, grok=False) == ()


@pytest.mark.usefixtures("grok")
def test_a_grok_backed_turn_says_its_rung_after_effort(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(_turn())
    # `medium` is no id this account lists, which Cursor's own would have refused.
    _cursor(effort="medium").new(tmp_path)("go")
    argv = spawner.last.args
    at = argv.index("--model")
    assert argv[at : at + 4] == ["--model", "gpt-5.2", "--effort", "medium"]


@pytest.mark.usefixtures("grok")
def test_grok_builds_function_calls_are_rows_and_its_task_a_subagent(
    spawner: Spawner, tmp_path: Path
) -> None:
    def called(subtype: str, mark: str, name: str, arguments: str) -> dict[str, Any]:
        return {
            "type": "tool_call",
            "subtype": subtype,
            "call_id": mark,
            "tool_call": {"function": {"name": name, "arguments": arguments}},
        }

    spawner.answering(
        [
            {"type": "system", "subtype": "init", "session_id": "chat-1"},
            called("started", "g", "grep", '{"pattern": "TODO"}'),
            called("started", "t", "spawn_subagent", '{"description": "read tests"}'),
            called("completed", "t", "spawn_subagent", '{"description": "read tests"}'),
            called("started", "b", "list_dir", "not json"),
            {"type": "result", "subtype": "success", "result": "ok"},
        ]
    )
    events = list(_cursor().new(tmp_path).stream("go"))
    said = [(one.kind, one.text) for one in events if one.kind != "result"]
    assert said == [
        ("tool", "grep TODO"),
        ("subagent", "spawn_subagent read tests"),
        ("subagent-ends", "spawn_subagent read tests"),
        ("tool", "list_dir"),
    ]


def test_a_run_with_no_result_line_fails_for_what_it_said_on_stderr(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.answering(
        [{"type": "system", "subtype": "init", "session_id": "c"}],
        err="Error: Permission Denied: Grok Build isn't available for this account yet.",
    )
    with pytest.raises(Failed) as failed:
        _cursor().new(tmp_path)("go")
    assert "isn't available for this account" in str(failed.value.stderr)


def test_a_catalogue_grok_build_gave_has_its_turns_asked_as_grok_builds(
    spawner: Spawner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Behind a wrapper, say, where the command does not resolve into `~/.grok`.
    monkeypatch.setattr(
        models,
        "offered",
        offering(*(Model(one, GROK_EFFORTS) for one in ("gpt-5.2", "composer-2.5"))),
    )
    spawner.answering(_turn())
    _cursor(effort="medium").new(tmp_path)("go")
    argv = spawner.last.args
    at = argv.index("--model")
    assert argv[at : at + 4] == ["--model", "gpt-5.2", "--effort", "medium"]


def test_ask_grok_builds_cursor_agent_offers_its_effort_ladder() -> None:
    listing = CursorAgentDriver().listing()
    assert tuple(listing.read(PROFILE, _grok_lists)) == tuple(
        Model(name, GROK_EFFORTS)
        for name in ("auto-smart", "composer-2.5", "gemini-4-neon", "gpt-5.2")
    )


def test_the_profile_covers_grok_builds_sign_in_and_hosts() -> None:
    assert "~/.grok/auth.json" in PROFILE.creds
    assert {"cli-chat-proxy.grok.com"} <= set(PROFILE.hosts)
    assert "XAI_API_KEY" in PROFILE.ambient
    assert {sign.fault for sign in PROFILE.signs} == {"unlisted"}


def _nowhere(name: str) -> str | None:
    """No command of that name on PATH."""
    del name
    return None


def _grok_lists(argv: list[str]) -> str:
    """What Grok Build's `cursor-agent --list-models` prints."""
    del argv
    return _GROK_LISTS


def test_turns_check_the_combined_cursor_variant_and_service_tier(
    spawner: Spawner,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        models,
        "offered",
        offering(
            *(
                Model(name, ())
                for name in (*_ACCOUNT, "gpt-5.2-fast", "gpt-5.2-low-fast")
            )
        ),
    )
    spawner.answering(_turn())
    session = _cursor(service_tier="fast").new(tmp_path)
    with pytest.raises(Failed, match="Refresh models"):
        list(session.stream("unlisted tier", effort="high"))
    for level in ("low", "auto", None):
        list(session.stream("go", effort=level))
    assert [proc.args[proc.args.index("--model") + 1] for proc in spawner.started] == [
        "gpt-5.2-low-fast",
        "gpt-5.2-fast",
        "gpt-5.2-fast",
    ]


def test_a_cursor_stand_in_only_needs_the_variant_the_turn_will_use(
    spawner: Spawner, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        models, "offered", offering(Model("other", ()), Model("other-low", ()))
    )
    nous.then("cursor-agent/gpt-5.2", ["cursor-agent/other"])
    agent = _cursor(effort="high")
    notices: list[str] = []
    agent.watch(
        lambda _a, _s, e: notices.append(e.text) if e.kind == "notice" else None
    )
    session = agent.new(tmp_path)
    session.effort = "low"
    spawner.answering(_turn())
    answer = spawner.script
    spawner.script = lambda proc: (
        proc.exit(127) if "gpt-5.2-low" in proc.args else answer(proc)
    )
    assert session("go") == "done"
    assert "other-low" in spawner.last.args
    assert any("cursor-agent/other:low" in line for line in notices)
