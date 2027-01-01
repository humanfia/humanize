"""Cursor Agent, driven through `CursorAgent` against a stand-in `cursor-agent` on PATH.

The stand-in is a `cursor-agent --print --output-format stream-json`: one run per turn, the
prompt as the last word of its command line, answering in NDJSON that names the chat and ends
on a `result`. A turn resumes its chat with `--resume=<id>`.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import BaseModel

from cursor_agent_driver.agent import (
    CursorAgent,
    CursorAgentConfig,
)
from hmz.coganchor import models
from hmz.coganchor.agents import (
    SUBAGENTS,
    Failed,
    Moment,
    Occasion,
    ReflectiveTool,
    Unrecoverable,
)
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.model.accounts import Model
from tests.support.doubles_agents import MCP, Standins, kinds, standins
from tests.support.homes import setting

from ..support.owner_here import Here, owning

CONFIG = CursorAgentConfig(model="composer-2.5", effort="high")

CURSOR = r"""
import time

prompt = argv[-1]
note(prompt)
resumed = next((one for one in argv if one.startswith("--resume=")), "")
chat = resumed.partition("=")[2] or "chat-0001"

if prompt == "crash":
    print("cursor-agent: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
if prompt == "hang":
    time.sleep(600)
answer = prompt
servers_at = os.path.join(os.environ["CURSOR_CONFIG_DIR"], "mcp.json")
if prompt.startswith("tool "):
    _, name, word = prompt.split()
    with open(servers_at) as held:
        servers = json.load(held)["mcpServers"]
    listed, said = mcp(servers["humanize"], name, {"word": word})
    answer = ",".join(sorted(servers)) + ":" + ",".join(listed) + ":" + said
elif prompt == "servers":
    with open(servers_at) as held:
        answer = ",".join(sorted(json.load(held)["mcpServers"]))
out({"type": "system", "subtype": "init", "session_id": chat, "cwd": ".",
     "model": flags.get("--model", ""), "permissionMode": "default"})
out({"type": "tool_call", "subtype": "started", "call_id": "call-1",
     "tool_call": {"readToolCall": {"args": {"path": "src/x.py"}}}, "session_id": chat})
if prompt == "fleet":
    task = {"description": "read the tests"}
    out({"type": "tool_call", "subtype": "started", "call_id": "call-2",
         "tool_call": {"taskToolCall": {"args": task}}, "session_id": chat})
    out({"type": "tool_call", "subtype": "completed", "call_id": "call-2",
         "tool_call": {"taskToolCall": {"args": task,
                                        "result": {"success": {"content": "done"}}}},
         "session_id": chat})
out({"type": "assistant", "session_id": chat,
     "message": {"role": "assistant", "content": [{"type": "text", "text": prompt}]}})
if prompt == "unfinished":
    out({"type": "result", "subtype": "error", "is_error": True,
         "result": "it could not finish", "session_id": chat})
else:
    out({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 12,
         "result": answer, "session_id": chat,
         "usage": {"inputTokens": 100, "outputTokens": 20, "cacheReadTokens": 5,
                   "cacheWriteTokens": 3}})
"""


@pytest.fixture
def standin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("cursor-agent", MCP + CURSOR)
    return held


@pytest.fixture(params=["its owner", "itself"])
def cursor(
    request: pytest.FixtureRequest,
    standin: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Standins:
    """The CLI, started by the owner, or as in a copy of the driver's package by the engine."""
    if request.param == "its owner":
        owning(CursorAgent, "cursor-agent", tmp_path, monkeypatch)
    return standin


def test_a_turn_says_what_it_did_and_what_it_spent(cursor: Standins) -> None:
    said = list(CursorAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["tool", "text", "result"]
    assert "src/x.py" in said[0].text
    assert said[-1].text == "hello"
    assert sum(said[-1].tokens.values()) == 128
    assert said[-1].spent.output == 20


def test_each_turn_is_a_run_resuming_the_chat_it_opened(cursor: Standins) -> None:
    session = CursorAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    first, second = cursor.calls()
    assert "--print" in first.argv
    assert first.flag("--output-format") == "stream-json"
    assert not any(one.startswith("--resume") for one in first.argv)
    assert f"--resume={session.id}" in second.argv
    assert session.id == "chat-0001"
    assert first.env["HMZ_TEST_INHERITED"] == "from-the-flow"


def test_a_subagent_it_sends_out_is_said_and_fires_its_moments(
    cursor: Standins,
) -> None:
    agent = CursorAgent(CONFIG)
    seen: list[Moment] = []

    def watches(occasion: Occasion) -> None:
        seen.append(occasion.moment)

    for moment in SUBAGENTS:
        agent.hooks.on(moment, watches)

    said = list(agent.new().stream("fleet"))

    assert kinds(said) == ["tool", "subagent", "subagent-ends", "text", "result"]
    assert "read the tests" in said[1].text
    assert seen == [Moment.SUBAGENT_START, Moment.SUBAGENT_STOP]


def test_a_result_marked_as_an_error_is_a_failed_turn(cursor: Standins) -> None:
    session = CursorAgent(CONFIG).new()

    with pytest.raises(Failed, match="it could not finish"):
        session("unfinished")
    with pytest.raises(RuntimeError):
        _ = session.id


def test_a_run_that_exits_non_zero_is_a_failed_turn(cursor: Standins) -> None:
    with pytest.raises(Failed) as failed:
        CursorAgent(CONFIG).new()("crash")

    assert failed.value.returncode == 3
    assert "something broke" in str(failed.value.stderr)


def test_a_hung_run_is_ended_by_the_watchdog(
    cursor: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        CursorAgent(CONFIG).new()("hang")


class Word(BaseModel):
    word: str


@pytest.mark.parametrize("cursor", ["itself"], indirect=True)
def test_the_flows_tools_are_a_server_of_the_user_level_beside_theirs(
    cursor: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # Taken to be put up here though nothing is: what is checked is what Cursor is given.
    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del fence, sandbox
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    held = Fence.of(
        rules=[(".", "write")], online=True, workdir=tmp_path, home=tmp_path / "home"
    )
    theirs = tmp_path / "home/.cursor/mcp.json"
    theirs.parent.mkdir(parents=True, exist_ok=True)
    said = {"mcpServers": {"mine": {"command": "mine"}}}
    theirs.write_text(json.dumps(said))
    heard: list[str] = []

    def shout(given: Word) -> str:
        heard.append(given.word)
        return given.word.upper()

    def whisper(given: Word) -> str:
        return given.word.lower()

    session = CursorAgent(replace(CONFIG, fence=held)).new(tmp_path)
    session.offers([ReflectiveTool("shout", "Shouts a word.", shout, Word)])

    assert session("tool shout hello") == "humanize,mine:shout:HELLO"
    assert heard == ["hello"]

    session.offers([ReflectiveTool("whisper", "Whispers a word.", whisper, Word)])
    assert session("tool whisper HI") == "humanize,mine:whisper:hi"

    session.offers(None)
    assert session("servers") == "mine"
    assert json.loads(theirs.read_text()) == said
    assert all("--approve-mcps" not in one.argv for one in cursor.calls())


def _shouting(given: Word) -> str:
    return given.word.upper()


@pytest.mark.usefixtures("standin")
def test_an_owner_writes_the_flows_tools_beside_the_users_servers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "configs"))
    here = Here(tmp_path, "cursor-agent")
    theirs = tmp_path / "home/.cursor/mcp.json"
    theirs.parent.mkdir()
    said = json.dumps({"mcpServers": {"mine": {"command": "mine"}}})
    theirs.write_text(said)
    agent = CursorAgent(CONFIG)
    agent.owned = here.session(rules=[("/", "read"), (str(here.at / "work"), "write")])
    session = agent.new()
    session.offers([ReflectiveTool("shout", "Shouts a word.", _shouting, Word)])

    assert session("servers") == "humanize,mine"
    session.offers(None)
    assert session("servers") == "mine"

    assert [one["reads"] for one in here.of("home.open") if "reads" in one] == [
        ["mcp.json"]
    ]
    (written,) = here.of("home.write")
    (file,) = written["files"]
    assert file["path"] == "mcp.json"
    held = json.loads(file["text"])["mcpServers"]
    assert [held["humanize"]["command"], *held["humanize"].get("args", [])] == ["tools"]
    assert theirs.read_text() == said
    started = here.of("process.start")
    assert [one["needs"] for one in started] == [
        {"write": [str(tmp_path / "configs/cursor")]}
    ] * 2
    assert all("--force" in one["argv"] for one in started)

    theirs.write_text("{ // mine\n}")
    session.offers([ReflectiveTool("shout", "Shouts a word.", _shouting, Word)])
    with pytest.raises(Unrecoverable, match="cannot be read as JSON"):
        session("servers")
    assert len(here.of("process.start")) == 2
    assert not list((tmp_path / "homes").iterdir())


@pytest.mark.parametrize("has", [False, True])
def test_an_owner_has_it_keep_its_home_where_the_flow_runs_it_without_that_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, has: bool
) -> None:
    """So that the flow's tool is found there, while another variable is gone as the flow says."""
    if has:
        monkeypatch.setenv("CURSOR_CONFIG_DIR", str(tmp_path / "mine"))
    monkeypatch.setenv("ANOTHER", "mine")
    cursor = standins(tmp_path, monkeypatch, "CURSOR_CONFIG_DIR", "ANOTHER")
    cursor.install("cursor-agent", MCP + CURSOR)
    here = Here(tmp_path, "cursor-agent")
    placed = {"CURSOR_CONFIG_DIR": None, "ANOTHER": None}
    agent = CursorAgent(CONFIG)
    agent.owned = here.session()
    here.programs.opened["s1"]["placement"] = {"harness": {"env_vars": placed}}
    agent.env_vars = placed
    session = agent.new()
    session.offers([ReflectiveTool("shout", "Shouts a word.", _shouting, Word)])

    assert session("servers") == "humanize"

    (call,) = cursor.calls()
    assert Path(str(call.env["CURSOR_CONFIG_DIR"])).is_relative_to(tmp_path / "homes")
    assert call.env["ANOTHER"] is None


@pytest.mark.usefixtures("standin")
def test_an_owner_that_holds_it_to_nothing_has_every_tool_run_unasked(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "cursor-agent")
    agent = CursorAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new()
    session.offers([ReflectiveTool("shout", "Shouts a word.", _shouting, Word)])

    assert session("servers") == "humanize"
    assert "--force" in here.of("process.start")[0]["argv"]


@pytest.mark.usefixtures("standin")
def test_an_owner_is_named_no_directory_by_a_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "rel")
    here = Here(tmp_path, "cursor-agent")
    agent = CursorAgent(CONFIG)
    agent.owned = here.session(rules=[("/", "read")])

    assert agent.new()("hello") == "hello"

    (started,) = here.of("process.start")
    assert started["needs"] == {"write": [str(Path.home() / ".config/cursor")]}


@pytest.mark.usefixtures("standin")
def test_an_owner_that_runs_it_elsewhere_cannot_have_it_offered_the_flows_tools(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "cursor-agent")
    agent = CursorAgent(CONFIG)
    agent.owned = here.session(where="there", given=None, unpacked=None)
    session = agent.new()

    with pytest.raises(NotImplementedError, match="but on the machine of the work"):
        session.offers([ReflectiveTool("shout", "Shouts a word.", _shouting, Word)])
    session.offers(None)
    assert session("hello") == "hello"
    assert not here.of("home.write")


#: A stand-in `cursor-agent --list-models`: the heading, a coloured line, and the tip.
LISTS = r"""
print("Available models\n")
print("\x1b[1mauto\x1b[0m - Auto (current)")
print("gpt-5.2 - GPT-5.2")
print("gpt-5.2-low - GPT-5.2 Low")
print("composer-2.5")
print("Tip: use --model to choose one")
"""


@pytest.mark.usefixtures("asking")
def test_its_models_are_asked_through_its_builtin_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("cursor-agent", LISTS)
    assert models.ask("cursor-agent") == (
        Model("auto", ()),
        Model("gpt-5.2", ("low",)),
        Model("gpt-5.2-low", ("low",)),
        Model("composer-2.5", ()),
    )
