"""Where a turn goes when the nous taking it cannot: tries again, then its `then`, or a graph.

A concrete nous is `CLI[@ACCOUNT]/MODEL[:EFFORT]`, and what is written down about one with
`nous.then`, `nous.retrying` and `nous.put` -- into the test's own Humanize home -- is what a
failed turn reads.
Each place here is a stand-in CLI on PATH: an `opencode run` that fails as many times as the
file `fails` beside it says before it answers, and a `claude` that is either absent or exits.
"""

from __future__ import annotations

import dataclasses
import json
import threading
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, cast

import pytest

from hmz.coganchor import models, nous
from hmz.coganchor.agents import (
    AgentBase,
    Allowance,
    Budget,
    Event,
    Failed,
    Ledger,
    Moment,
    Occasion,
    Question,
    SessionBase,
    Unrecoverable,
    Verdict,
)
from hmz.coganchor.fence import Fence
from hmz.daemon._internal.model.accounts import Model
from hmz.daemon._internal.model.nous import Graph, Node, Nous, chain
from hmz.flows import (
    Agent,
    AgentCollection,
    AskUserHookAgentMixin,
    AskUserHookParams,
    AskUserHookResult,
    EnvCollection,
    EnvDriverKind,
    FlowContext,
    FlowParams,
    HarnessKind,
    Permission,
    flow,
)
from hmz.harnessdrivers.builtin.claude.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.dsh.agent import DshAgent, DshAgentConfig
from hmz.harnessdrivers.builtin.mcode.mcode_agent import (
    MiniMaxCodeAgent,
    MiniMaxCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.opencode.opencode_agent import (
    OpencodeAgent,
    OpencodeAgentConfig,
)
from hmz.harnessdrivers.builtin.pi.agent import PiAgent, PiAgentConfig
from hmz.runtime.flowing import AgentSpec, open_agent
from hmz.runtime.flowing.specs import parse_agents
from hmz.runtime.flowing.spi import HookTable, Placement
from hmz.runtime.runner import Runner
from tests.support.coganchor.doubles_u4 import offering
from tests.support.daemon.agents_helpers import CLAUDE as CLAUDE_RUN
from tests.support.daemon.agents_helpers import CLAUDE_SPENDING
from tests.support.daemon.agents_helpers import OPENCODE as OPENCODE_REACHING
from tests.support.doubles_agents import (
    CODEX,
    Standins,
    kinds,
    serving,
    standins,
)
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.runtime.flowing import AgentDriver, FlowImpl

CLAUDE = ClaudeCodeAgentConfig(model="claude-stand-in", effort="high")
OPENCODE = OpencodeAgentConfig(model="opencode/stand-in", effort="high")

OPENCODE_RUN = r"""
import pathlib, time

said = sys.stdin.read()
note(said)
fails = pathlib.Path(sys.argv[0]).with_name("fails")
left = int(fails.read_text()) if fails.exists() else 0
if left:
    fails.write_text(str(left - 1))
    print("opencode: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
if said == "hang":
    time.sleep(600)
session = flags.get("--session", "ses_stand_in")
out({"type": "text", "sessionID": session, "part": {"id": "p1", "type": "text",
                                                    "text": "from opencode: " + said}})
if said == "busy":
    time.sleep(600)
out({"type": "step_finish", "sessionID": session,
     "part": {"id": "p2", "type": "step-finish", "reason": "stop",
              "tokens": {"total": 3, "input": 2, "output": 1, "reasoning": 0,
                         "cache": {"read": 0, "write": 0}}}})
"""

CLAUDE_CRASHING = r"""
note()
print("claude: something broke", file=sys.stderr, flush=True)
sys.exit(3)
"""


@pytest.fixture
def places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("opencode", OPENCODE_RUN)
    return held


def _failing(places: Standins, times: int) -> None:
    (places.bin / "fails").write_text(str(times))


def test_a_cli_that_is_not_installed_falls_back_to_the_next_place(
    places: Standins,
) -> None:
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    agent = ClaudeCodeAgent(CLAUDE)

    assert agent("hello") == "from opencode: hello"

    stood_in = agent.stand_in("opencode/opencode/stand-in")
    assert isinstance(stood_in, OpencodeAgent)
    assert stood_in.spec == "opencode/opencode/stand-in"
    assert stood_in.effort == "high"
    assert places.said("opencode") == ["hello"]


def test_a_place_whose_turn_fails_falls_back_along_its_chain(
    places: Standins,
) -> None:
    places.install("claude", CLAUDE_CRASHING)
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    said: list[Event] = []
    agent = ClaudeCodeAgent(CLAUDE)
    agent.watch(lambda _agent, _session, event: said.append(event))

    assert agent.new()("hello") == "from opencode: hello"

    assert len(places.calls("claude")) == 1
    assert kinds(said) == ["begins", "notice", "text", "result", "ends"]
    assert "carrying on as opencode/opencode/stand-in" in said[1].text


@pytest.mark.parametrize(
    ("fallback", "output"),
    [("opencode/opencode/stand-in", 1), ("codex/gpt-stand-in", 7)],
)
def test_a_stand_in_spends_the_sessions_turn_budget_and_is_charged_once(
    places: Standins, fallback: str, output: int
) -> None:
    # Opencode reports on the turn's thread. Codex reports on its shared reader.
    places.install("codex", CODEX)
    nous.then("claude/claude-stand-in", [fallback])
    agent = ClaudeCodeAgent(CLAUDE)
    agent.allowance = Ledger(Allowance(tokens=1), [agent])
    session = agent.new()
    session.budget = Budget(output=output, then="fail")

    try:
        with pytest.raises(Unrecoverable, match="turn cut off"):
            session("hello")
        stood_in = agent.stand_in(fallback)
        assert stood_in is not None
        assert agent.spent().output == 0
        assert session.spent().output == stood_in.spent().output == output
        assert agent.allowance.reads().output == output
    finally:
        agent.stop()


def test_a_failed_attempt_and_its_stand_in_share_one_turn_budget(
    places: Standins,
) -> None:
    places.install("claude", CLAUDE_SPENDING)
    nous.then("claude/model-cheap", ["claude/model-dear"])
    agent = ClaudeCodeAgent(dataclasses.replace(CLAUDE, model="model-cheap"))
    session = agent.new()
    session.budget = Budget(output=10, then="fail")

    try:
        with pytest.raises(Unrecoverable, match="10 output tokens"):
            session("go")
        assert agent.spent().output == 6
        assert session.spent().output == 10
    finally:
        agent.stop()


def test_a_hook_is_told_of_the_tool_a_stand_in_reached_for(places: Standins) -> None:
    places.install("claude", CLAUDE_CRASHING)
    places.install("opencode", OPENCODE_REACHING)
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    agent = ClaudeCodeAgent(CLAUDE)
    seen: list[tuple[str, str]] = []
    agent.hooks.on(
        Moment.PRE_TOOL_USE,
        lambda occasion: seen.append((occasion.tool, occasion.about)),
    )

    assert agent.new()("hello") == "hello"

    assert seen == [("bash", "echo hello")]


def test_a_hook_gates_the_tool_a_stand_in_of_the_same_harness_reaches_for(
    places: Standins,
) -> None:
    # The original model's CLI is down; the one fallen back to asks its own hook table.
    places.install(
        "claude",
        CLAUDE_RUN.replace(
            "note()\n",
            'note()\nif flags.get("--model") == "claude-stand-in":\n    sys.exit(3)\n',
            1,
        ),
    )
    nous.then("claude/claude-stand-in", ["claude/claude-elsewhere"])
    agent = ClaudeCodeAgent(CLAUDE)
    seen: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="never that")

    agent.hooks.on(Moment.PRE_TOOL_USE, refuse, tool="Bash")

    decided = json.loads(agent.new()("gate"))["hookSpecificOutput"]

    assert decided["permissionDecisionReason"] == "never that"
    assert [(one.agent, one.about) for one in seen] == [(agent.id, "rm -rf /")]


def test_a_permission_a_stand_in_asks_for_is_put_to_the_hook_as_its_agents(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del fence, sandbox
        return argv

    # A fence is what routes requests over the stream; the wall itself is not put up.
    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    places.install(
        "claude",
        CLAUDE_RUN.replace(
            "note()\n",
            'note()\nif flags.get("--model") == "claude-stand-in":\n    sys.exit(3)\n',
            1,
        ),
    )
    nous.then("claude/claude-stand-in", ["claude/claude-elsewhere"])
    agent = ClaudeCodeAgent(
        dataclasses.replace(CLAUDE, fence=Fence(write=("/w",), online=True))
    )
    seen: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="not that file")

    agent.hooks.on(Moment.PERMISSION_REQUEST, refuse)

    assert agent.new()("ask") == "deny:not that file"
    assert [(one.agent, one.tool) for one in seen] == [(agent.id, "Write")]


def test_a_question_a_stand_in_stops_to_ask_is_put_to_whoever_answers_for_the_agent(
    places: Standins,
) -> None:
    del places
    agent = ClaudeCodeAgent(CLAUDE)
    stood_in = agent.stand_in("opencode/opencode/stand-in")
    assert stood_in is not None
    told: list[str] = []
    agent.hooks.on(Moment.NOTIFICATION, lambda occasion: told.append(occasion.said))
    # Set after the stand-in was made, as a run sets it.
    agent.ask = lambda question: f"answered {question.text}"

    assert stood_in.asked(Question(text="Which?")) == "answered Which?"
    assert told == ["Which?"]


def test_a_place_with_no_chain_fails_as_a_turn_always_has(places: Standins) -> None:
    places.install("claude", CLAUDE_CRASHING)

    with pytest.raises(Failed) as failed:
        ClaudeCodeAgent(CLAUDE).new()("hello")

    assert failed.value.returncode == 3
    assert places.calls("opencode") == []


# Short of the 600s the endpoint would hold the turn without the watchdog, and long enough
# for litellm's first import on a cold runner.
@pytest.mark.timeout(60)
def test_a_place_fallen_back_to_that_the_watchdog_gives_up_on_fails_the_turn(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The turn is taken in a session of the place fallen back to, as a turn of that session's
    # own: the watchdog over it gives up on an endpoint gone silent as it would on its own,
    # and the turn fails, rather than answering with what a cut-off leaves,
    # which is nothing.
    places.install("claude", CLAUDE_CRASHING)
    nous.then("claude/claude-stand-in", ["litellm/openai/stand-in"])
    setting("watchdog", value=1)
    for endpoint in serving():
        monkeypatch.setenv("OPENAI_BASE_URL", endpoint.url)
        monkeypatch.setenv("OPENAI_API_BASE", endpoint.url)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-stand-in")
        with pytest.raises(Failed, match="the watchdog stopped this turn"):
            ClaudeCodeAgent(CLAUDE).new()("hang")


def _cut_after_first_words(session: SessionBase, prompt: str) -> list[str]:
    """Takes a turn on a thread, cuts it off once the agent has said anything, and waits."""
    speaking = threading.Event()
    said: list[str] = []

    def taking() -> None:
        for event in session.stream(prompt):
            if event.kind == "text":
                speaking.set()
            elif event.kind == "result":
                said.append(event.text)

    turn = threading.Thread(target=taking, daemon=True)
    turn.start()
    assert speaking.wait(15)
    session.cut(why="the flow cut the conversation off")
    turn.join(15)
    assert not turn.is_alive()
    return said


def test_a_cut_ends_the_turn_where_it_was_moved_on_what_it_had_said(
    places: Standins,
) -> None:
    # Claude is not installed, so the turn is taken by Codex, on an app server that hears an
    # interrupt only at its next answer -- and the turn sends none after its first words.
    places.install("codex", CODEX)
    nous.then("claude/claude-stand-in", ["codex/gpt-stand-in"])
    agent = ClaudeCodeAgent(CLAUDE)
    session = agent.new()
    try:
        assert _cut_after_first_words(session, "long") == ["busy"]
        # And the thread the cut turn was taking is the one the next turn goes on in.
        assert session("again") == "again"
        assert [
            json.loads(said.removeprefix("thread/resume "))["threadId"]
            for said in places.said("codex")
            if said.startswith("thread/resume ")
        ] == ["t-1"]
    finally:
        agent.stop()


def test_a_turn_failed_where_it_was_moved_leaves_no_conversation_open_there(
    places: Standins,
) -> None:
    # The budget is the turn's own, and failing it fails the turn wherever the turn went: the
    # conversation opencode named is not one the next turn goes on in.
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    session = ClaudeCodeAgent(CLAUDE).new()
    session.budget = Budget(seconds=3, when="immediately", then="fail")

    with pytest.raises(Unrecoverable):
        session("busy")
    session.budget = None

    assert session("again") == "from opencode: again"
    assert places.calls("opencode")[-1].flag("--session") is None


def test_a_cut_as_the_turn_moves_ends_it_before_the_next_place_is_asked(
    places: Standins,
) -> None:
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    agent = ClaudeCodeAgent(CLAUDE)
    session = agent.new()

    def cutting(_agent: AgentBase, whose: SessionBase | None, event: Event) -> None:
        if whose is session and "carrying on as" in event.text:
            session.cut(why="the flow cut the conversation off")

    agent.watch(cutting)
    try:
        assert session("hello") == ""
        assert places.said("opencode") == []
    finally:
        agent.stop()


def test_a_place_told_to_try_again_does_so_before_falling_back(
    places: Standins,
) -> None:
    nous.retrying("opencode/opencode/stand-in", 1, "constant", 0)
    _failing(places, 1)

    assert OpencodeAgent(OPENCODE).new()("hello") == "from opencode: hello"

    assert places.said("opencode") == ["hello", "hello"]


def test_a_place_out_of_tries_and_places_raises_the_last_failure(
    places: Standins,
) -> None:
    nous.retrying("opencode/opencode/stand-in", 1, "constant", 0)
    _failing(places, 5)

    with pytest.raises(Failed) as failed:
        OpencodeAgent(OPENCODE).new()("hello")

    assert failed.value.returncode == 3
    assert len(places.calls("opencode")) == 2


def test_a_turn_no_try_could_change_is_neither_tried_again_nor_moved(
    places: Standins,
) -> None:
    nous.retrying("opencode/opencode/stand-in", 3, "constant", 0)
    nous.then("opencode/opencode/stand-in", ["claude/claude-stand-in"])
    places.install("claude", CLAUDE_CRASHING)
    session = OpencodeAgent(OPENCODE).new()
    # Long enough for the stand-in to have started and said so under a loaded runner.
    session.budget = Budget(seconds=3, when="immediately", then="fail")

    with pytest.raises(Unrecoverable):
        session("hang")

    assert len(places.calls("opencode")) == 1
    assert places.calls("claude") == []


def test_a_virtual_nous_is_an_agent_like_any_other(places: Standins) -> None:
    # Configured at `smart`, the agent is built where `smart` starts and its turns are walked
    # through it: claude is not installed, and the edge for that fault goes to opencode.
    nous.put(
        Nous(
            "smart",
            graph=Graph(
                "first",
                (
                    Node(
                        "first", use="claude/claude-stand-in", on=(("missing", "then"),)
                    ),
                    Node("then", use="opencode/opencode/stand-in:low"),
                ),
            ),
        )
    )
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="smart")
    )

    assert agent.nous == "smart"
    assert agent("hello") == "from opencode: hello"
    stood_in = agent.stand_in("opencode/opencode/stand-in:low")
    assert stood_in is not None
    assert stood_in.effort == "low"


@pytest.mark.parametrize(
    ("made", "carried"),
    [
        # Not thinking is not thinking, on a ladder with more rungs below where `off` was.
        (lambda: DshAgent(DshAgentConfig(model="dsh-stand-in", effort="off")), "none"),
        # Thinking a little never lands on the rung that does not think.
        (lambda: PiAgent(PiAgentConfig(model="pi/stand-in", effort="minimal")), "low"),
        (lambda: PiAgent(PiAgentConfig(model="pi/stand-in", effort="max")), "max"),
    ],
)
def test_an_effort_is_carried_down_the_ladder_of_the_cli_taking_over(
    places: Standins, made: Callable[[], AgentBase], carried: str
) -> None:
    agent = made()

    stood_in = agent.stand_in("agy/gemini-3-pro")

    assert stood_in is not None
    assert stood_in.effort == carried


@pytest.mark.parametrize("level", ["low", "max"])
def test_only_swarm_backends_keep_the_prefix(places: Standins, level: str) -> None:
    agent = ClaudeCodeAgent(CLAUDE).stand_in(f"kimi/stand-in:swarm{level}")
    assert agent is not None
    for cli, expected in [("claude", level), ("kimi", f"swarm{level}")]:
        target = agent.stand_in(f"{cli}/other")
        assert target is not None
        assert target.effort == expected


@pytest.mark.parametrize("configured", ["", "auto"])
def test_a_turn_effort_follows_an_unpinned_fallback(
    places: Standins, configured: str
) -> None:
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    session = ClaudeCodeAgent(dataclasses.replace(CLAUDE, effort=configured)).new()
    list(session.stream("hard", effort="ultracode"))
    list(session.stream("default", effort="auto"))
    session("ordinary")

    assert [call.flag("--variant") for call in places.calls("opencode")] == [
        "max",
        None,
        None,
    ]
    assert [call.flag("--session") for call in places.calls("opencode")] == [
        None,
        "ses_stand_in",
        "ses_stand_in",
    ]


def test_configured_agent_effort_wins_over_a_turn_request(places: Standins) -> None:
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    session = ClaudeCodeAgent(dataclasses.replace(CLAUDE, effort="high")).new()
    list(session.stream("try-low", effort="low"))
    list(session.stream("try-auto", effort="auto"))

    assert [call.flag("--variant") for call in places.calls("opencode")] == [
        "high",
        "high",
    ]
    assert session.effort == "high"


def test_reconfigured_agent_effort_and_session_effort_propagate_to_fallbacks(
    places: Standins,
) -> None:
    nous.then("claude/claude-stand-in", ["opencode/opencode/stand-in"])
    agent = ClaudeCodeAgent(dataclasses.replace(CLAUDE, effort=""))
    session = agent.new()
    session.effort = "low"
    session("inherited-low")
    # Reconfiguring or setting agent.effort updates unpinned stand-ins in place,
    # keeping the moved conversation history intact; an explicit session.effort still
    # wins on an unpinned fallback just as it does on the primary route.
    agent.reconfigure(dataclasses.replace(agent.config, effort="high"))
    session("session-wins")
    session.effort = ""
    list(session.stream("after-pin", effort="low"))
    agent.reconfigure(dataclasses.replace(agent.config, effort="auto"))
    list(session.stream("after-unpin", effort="low"))
    agent.effort = "high"
    list(session.stream("after-setter-pin", effort="low"))
    agent.effort = ""
    list(session.stream("after-setter-clear", effort="low"))
    list(agent.new().stream("sibling-after-unpin", effort="low"))

    calls = places.calls("opencode")
    assert [call.flag("--variant") for call in calls] == [
        "low",
        "low",
        "high",
        "low",
        "high",
        "low",
        "low",
    ]
    assert [call.flag("--session") for call in calls] == [
        None,
        "ses_stand_in",
        "ses_stand_in",
        "ses_stand_in",
        "ses_stand_in",
        "ses_stand_in",
        None,
    ]


def test_cached_fallback_follows_catalogue_changes_and_keeps_its_session(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    nous.then("claude/claude-stand-in", ["opencode/backup"])
    agent = ClaudeCodeAgent(CLAUDE)
    session = agent.new()
    for allowed in (False, True, False, True):
        monkeypatch.setattr(
            models,
            "offered",
            offering(Model("backup", ("high" if allowed else "low",))),
        )
        if allowed:
            assert (
                list(session.stream("hello", effort="high"))[-1].text
                == "from opencode: hello"
            )
        else:
            with pytest.raises(Failed):
                list(session.stream("refused", effort="high"))
    assert [call.flag("--session") for call in places.calls("opencode")] == [
        None,
        "ses_stand_in",
    ]


def test_entry_and_fallback_nodes_check_the_models_rungs_for_this_turn(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        models,
        "offered",
        offering(
            Model(name="minimax/plain", efforts=("low",)),
            Model(name="low-only", efforts=("low",)),
            Model(name="backup", efforts=("low", "high")),
        ),
    )
    places.install(
        "mcode",
        """
note(sys.stdin.read())
out({"type": "exec.started", "sessionId": "mcode-session"})
out({"type": "item.completed", "item": {"type": "agent_message", "content": "done"}})
out({"type": "exec.completed", "result": {"status": "succeeded"}})
""",
    )
    # Entry node: low runs on mcode, high skips mcode and runs on the eligible fallback,
    # when a named effort is requested.
    nous.then("mcode/minimax/plain", ["opencode/backup"])
    entry = MiniMaxCodeAgent(
        MiniMaxCodeAgentConfig(model="minimax/plain", effort="")
    ).new()
    list(entry.stream("entry-low", effort="low"))
    list(entry.stream("entry-high", effort="high"))

    # Fallback nodes: model-checked drivers (mcode and opencode) skip ineligible fallbacks.
    nous.then(
        "claude/claude-stand-in",
        ["mcode/minimax/plain", "opencode/low-only", "opencode/backup"],
    )
    kept = ClaudeCodeAgent(dataclasses.replace(CLAUDE, effort=""))
    fallback = kept.new()
    list(fallback.stream("fb-low", effort="low"))
    list(fallback.stream("fb-high", effort="high"))

    assert places.said("mcode") == ["entry-low", "fb-low"]
    assert places.said("opencode") == ["entry-high", "fb-high"]
    assert all(call.flag("--effort") == "low" for call in places.calls("mcode"))
    assert all(call.flag("--model") == "backup" for call in places.calls("opencode"))
    assert all(call.flag("--variant") == "high" for call in places.calls("opencode"))

    # The default is unsupported by MiniMax, but the session runs at low.
    pinned = ClaudeCodeAgent(CLAUDE).new()
    pinned.effort = "low"
    assert pinned("inherited") == "done"
    for level in ("low", "auto"):
        assert list(pinned.stream("pinned", effort=level))[-1].text == "done"
    assert [call.flag("--effort") for call in places.calls("mcode")[-3:]] == ["low"] * 3

    # Returning to low resumes the same conversation.
    list(fallback.stream("resumed", effort="low"))
    assert places.calls("mcode")[-1].flag("--session") == "mcode-session"


@pytest.mark.parametrize(
    "target", ["opencode/opencode/stand-in", "opencode/opencode/stand-in:low"]
)
async def test_virtual_entry_pin_is_local_to_its_node(
    places: Standins,
    target: str,
) -> None:
    places.install("claude", CLAUDE_CRASHING)
    graph = Graph(
        "a",
        (
            Node("a", use="claude/claude-stand-in:low", on=(("*", "b"),)),
            Node("b", use=target),
        ),
    )
    nous.put(Nous("pinned", graph=graph))
    driver = open_agent(parse_agents(["worker=pinned"])[0])
    opened = await driver.open(
        Placement(EnvDriverKind.LOCAL, "", PurePosixPath(places.bin)),
        permission=Permission(preset="danger-full-access"),
        skills=(),
        hooks=HookTable(),
    )
    try:
        list(opened.coganchor.stream("plan", effort="max"))
    finally:
        await driver.close()
    assert [call.flag("--effort") for call in places.calls("claude")] == ["low"]
    assert [call.flag("--variant") for call in places.calls("opencode")] == [
        "low" if target.endswith(":low") else "max"
    ]


def test_goal_fallback_skips_non_goal_harnesses(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    places.install("claude", CLAUDE_RUN)
    monkeypatch.setattr(
        models,
        "offered",
        offering(
            Model("claude-stand-in", ("low",)),
            Model("claude-backup", ("low", "max")),
        ),
    )
    graph = Graph(
        "a",
        (
            Node("a", use="claude/claude-stand-in", on=(("missing", "b"),)),
            Node("b", use="opencode/opencode/stand-in", on=(("missing", "c"),)),
            Node("c", use="claude/claude-backup"),
        ),
    )
    nous.put(Nous("goal-route", graph=graph))
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="", nous="goal-route")
    )
    session = agent.new()
    assert session.pursue("ship", effort="max") == "/goal ship"
    assert places.calls("opencode") == []
    assert places.said("claude") == ["/goal ship"]
    assert {
        (call.flag("--model"), call.flag("--effort")) for call in places.calls("claude")
    } == {("claude-backup", "max")}


def test_same_model_unpinned_fallback_does_not_inherit_entry_pin(
    places: Standins,
) -> None:
    graph = Graph(
        "a",
        (
            Node("a", use="opencode/opencode/stand-in:low", on=(("*", "b"),)),
            Node("b", use="opencode/opencode/stand-in"),
        ),
    )
    nous.put(Nous("same", graph=graph))
    session = OpencodeAgent(
        dataclasses.replace(OPENCODE, effort="low", nous="same")
    ).new()
    for effort in ("high", "auto"):
        _failing(places, 1)
        list(session.stream("plan", effort=effort))
    assert [call.flag("--variant") for call in places.calls("opencode")] == [
        "low",
        "high",
        "low",
        None,
    ]


def test_a_fault_with_no_edge_fails_the_graph(places: Standins) -> None:
    nous.put(
        Nous(
            "smart",
            graph=Graph(
                "first",
                (
                    Node(
                        "first",
                        use="claude/claude-stand-in",
                        on=(("throttled", "then"),),
                    ),
                    Node("then", use="opencode/opencode/stand-in"),
                ),
            ),
        )
    )
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="smart")
    )

    with pytest.raises(Failed) as failed:
        agent.new()("hello")

    assert failed.value.returncode == 127
    assert places.calls("opencode") == []


def test_a_graph_none_of_whose_nous_can_take_the_turn_fails_as_missing(
    places: Standins,
) -> None:
    # opencode has no effort `zzz`, so the only nous the graph reaches names no stand-in and
    # nothing runs: a failure of the `missing` kind that names it, not a bug.
    nous.put(
        Nous(
            "one",
            graph=Graph("only", (Node("only", use="opencode/opencode/stand-in:zzz"),)),
        )
    )
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="one")
    )

    with pytest.raises(Failed) as failed:
        agent.new()("hello")

    assert failed.value.fault == "missing"
    assert failed.value.returncode != 127
    assert "opencode/opencode/stand-in:zzz" in str(failed.value)
    assert places.calls("opencode") == []
    assert places.calls("claude") == []


def test_a_balance_node_carries_on_to_another_member_and_keeps_it(
    places: Standins,
) -> None:
    # Two accounts' worth of one model, as two members: the one picked first is not installed
    # and the turn goes on to the other, which the conversation then starts at.
    places.install("claude", CLAUDE_CRASHING)
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "p",
                (
                    Node(
                        "p",
                        balance="least-busy",
                        among=(
                            ("claude/claude-stand-in", 2),
                            ("opencode/opencode/stand-in", 1),
                        ),
                    ),
                ),
            ),
        )
    )
    session = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="pool")
    ).new()

    assert session("hello") == "from opencode: hello"
    assert session("again") == "from opencode: again"

    assert len(places.calls("claude")) == 1
    assert places.said("opencode") == ["hello", "again"]


def test_a_balance_node_skips_unbuildable_members_without_spending_spread(
    places: Standins,
) -> None:
    # The heavier member names an unknown effort, so `stand_in` returns None and skips it
    # before running. Under `spread=1`, the balance still tries the eligible sibling.
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "p",
                (
                    Node(
                        "p",
                        balance="least-busy",
                        among=(
                            ("opencode/opencode/stand-in:zzz", 2),
                            ("opencode/opencode/stand-in", 1),
                        ),
                        spread=1,
                    ),
                ),
            ),
        )
    )
    session = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="pool")
    ).new()

    assert session("hello") == "from opencode: hello"
    assert session("again") == "from opencode: again"
    assert places.said("opencode") == ["hello", "again"]


def test_a_balance_node_with_spread_one_stops_after_a_real_failed_attempt(
    places: Standins,
) -> None:
    places.install("claude", CLAUDE_CRASHING)
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "p",
                (
                    Node(
                        "p",
                        balance="least-busy",
                        among=(
                            ("claude/claude-stand-in", 2),
                            ("opencode/opencode/stand-in", 1),
                        ),
                        spread=1,
                    ),
                ),
            ),
        )
    )
    session = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="pool")
    ).new()

    with pytest.raises(Failed) as failed:
        session("hello")

    assert failed.value.returncode == 3
    assert len(places.calls("claude")) == 1
    assert places.calls("opencode") == []


def test_an_entirely_unbuildable_balance_follows_its_missing_edge(
    places: Standins,
) -> None:
    places.install(
        "claude",
        """
note()
print("401 unauthorized", file=sys.stderr, flush=True)
sys.exit(3)
""",
    )
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "entry",
                (
                    Node("entry", use="claude/claude-stand-in", on=(("refused", "p"),)),
                    Node(
                        "p",
                        balance="least-busy",
                        among=(
                            ("opencode/opencode/first:zzz", 2),
                            ("opencode/opencode/second:zzz", 1),
                        ),
                        spread=1,
                        on=(("missing", "fallback"),),
                    ),
                    Node("fallback", use="opencode/opencode/stand-in"),
                ),
            ),
        )
    )
    session = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-stand-in", effort="high", nous="pool")
    ).new()

    assert session("hello") == "from opencode: hello"
    assert len(places.calls("claude")) == 1
    assert places.said("opencode") == ["hello"]


OPENCODE_FORKING = r"""
said = sys.stdin.read()
note(said)
session = flags.get("--session") or "ses_" + flags["--model"].rpartition("/")[2]
if "--fork" in argv:
    session += "_forked"
out({"type": "text", "sessionID": session, "part": {"id": "p1", "type": "text",
                                                    "text": session + ": " + said}})
out({"type": "step_finish", "sessionID": session,
     "part": {"id": "p2", "type": "step-finish", "reason": "stop",
              "tokens": {"total": 3, "input": 2, "output": 1, "reasoning": 0,
                         "cache": {"read": 0, "write": 0}}}})
"""


def test_a_fork_starts_on_the_answering_thread_then_retries_the_recovered_entry(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    places.install("opencode", OPENCODE_FORKING)
    nous.then("claude/claude-stand-in", ["opencode/backup"])
    monkeypatch.setattr(models, "offered", offering(Model("backup", ("low",))))
    agent = ClaudeCodeAgent(CLAUDE)
    notices: list[str] = []
    agent.watch(
        lambda _a, _s, e: notices.append(e.text) if e.kind == "notice" else None
    )
    parent = agent.new()
    parent.effort = "low"
    assert parent("seed") == "ses_backup: seed"
    assert any("carrying on as opencode/backup:low" in text for text in notices)
    places.install("claude", CLAUDE_RUN)
    for child in (parent.fork(), parent.fork(into=ClaudeCodeAgent(CLAUDE))):
        assert child("branch") == "ses_backup_forked: branch"
        assert child("recovered") == "recovered"
    assert [call.flag("--variant") for call in places.calls("opencode")] == ["low"] * 3


def test_a_session_answered_at_a_stand_in_is_forked_and_kept_as_that_conversation(
    places: Standins, tmp_path: Path
) -> None:
    # Two models dealt in turn: the second session's turns are all the other member's, in a
    # conversation of the stand-in's, and that conversation is the one a fork carries on.
    places.install("opencode", OPENCODE_FORKING)
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "p",
                (
                    Node(
                        "p",
                        balance="round-robin",
                        among=(
                            ("opencode/opencode/stand-in", 1),
                            ("opencode/opencode/other", 1),
                        ),
                    ),
                ),
            ),
        )
    )
    agent = OpencodeAgent(dataclasses.replace(OPENCODE, nous="pool"))
    first, second = agent.new(), agent.new()
    assert first("one") == "ses_stand-in: one"
    assert second("two") == "ses_other: two"

    assert second.id == second.named == "ses_other"
    assert second.forks
    child = second.fork()
    assert child("three") == "ses_other_forked: three"
    assert child.id == "ses_other_forked"
    assert child("four") == "ses_other_forked: four"
    # And by another agent at the same nous, which is how a flow's fork is taken.
    another = OpencodeAgent(dataclasses.replace(OPENCODE, nous="pool"))
    assert second.fork(into=another)("there") == "ses_other_forked: there"
    # The conversation forked goes on where it was, and a fork of it is cut where it was asked.
    late = second.fork()
    assert second("five") == "ses_other: five"
    with pytest.raises(RuntimeError, match="taken a turn since"):
        late("too late")

    # Kept as that conversation too: its files, where the agent's sessions are.
    kept = agent.kept()
    assert kept is not None
    (kept / "storage").mkdir(parents=True, exist_ok=True)
    (kept / "storage" / "ses_other.json").write_text("{}")
    second.keep(tmp_path / "copy")
    assert (tmp_path / "copy" / "storage" / "ses_other.json").read_text() == "{}"


#: An `opencode run` that answers with the model it was asked for.
OPENCODE_NAMING = r"""
said = sys.stdin.read()
note(said)
session = flags.get("--session", "ses_stand_in")
out({"type": "text", "sessionID": session,
     "part": {"id": "p1", "type": "text", "text": flags["--model"] + ": " + said}})
out({"type": "step_finish", "sessionID": session,
     "part": {"id": "p2", "type": "step-finish", "reason": "stop",
              "tokens": {"total": 3, "input": 2, "output": 1, "reasoning": 0,
                         "cache": {"read": 0, "write": 0}}}})
"""


class Rewriting(AgentCollection):
    worker: Agent


@flow(agents=Rewriting, envs=EnvCollection, params=FlowParams)
async def rewriting(
    task: str,
    *,
    agents: Rewriting,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> list[str]:
    said = [await agents.worker.run("before", session=await agents.worker.spawn())]
    # Written while the run goes: another try at claude, and another place to go after it.
    nous.put(
        Nous(
            "claude/claude-stand-in",
            tries=1,
            policy="none",
            then=chain([f"opencode/opencode/{task}"]),
        )
    )

    # In a session opened since, whose agent is made after the nous was written.
    said.append(await agents.worker.run("after", session=await agents.worker.spawn()))
    return said


def test_a_run_keeps_the_nous_it_began_with_and_the_next_run_reads_it_again(
    places: Standins, tmp_path: Path
) -> None:
    places.install("claude", CLAUDE_CRASHING)
    places.install("opencode", OPENCODE_NAMING)
    nous.then("claude/claude-stand-in", ["opencode/opencode/first"])

    def ran(worker: str | AgentDriver, task: str) -> object:
        return Runner(
            cast("FlowImpl", rewriting),
            agents={"worker": worker},
            budget={"cost": 1},
            workspace=tmp_path,
        ).run(task)

    assert ran("claude/claude-stand-in", "second") == [
        "opencode/first: before",
        "opencode/first: after",
    ]
    # One try at claude a turn, as the book said when the run began.
    assert len(places.calls("claude")) == 2
    # The next run reads what the last one wrote, and keeps it as well, a driver made
    # before the run was ever thought of included.
    made = open_agent(
        AgentSpec("worker", HarnessKind.CLAUDE, "", "claude-stand-in", "", "claude")
    )
    assert ran(made, "third") == ["opencode/second: before", "opencode/second: after"]
    assert len(places.calls("claude")) == 2 + 2 * 2


#: A `claude` that asks its user a question over the stream before it answers, at the model
#: `claude-asker`, and fails at any other model as `CLAUDE_CRASHING` does.
CLAUDE_ASKING = r"""
if "--version" in argv:
    print("2.1.339 (Claude Code)")
    sys.exit(0)
note()
if flags.get("--model") != "claude-asker":
    print("claude: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
session = flags.get("--session-id") or flags.get("--resume") or "s-none"
out({"type": "system", "subtype": "init", "session_id": session,
     "served_by_anthropic": True, "apiKeySource": "none",
     "model": flags.get("--model"),
     "permissionMode": flags.get("--permission-mode", "default")})
for line in sys.stdin:
    said = json.loads(line)["message"]["content"][0]["text"]
    out({"type": "control_request", "request_id": "r1", "request": {
        "subtype": "can_use_tool", "tool_name": "AskUserQuestion",
        "input": {"questions": [{"question": "Which?", "options": [{"label": "blue"}]}]}}})
    sys.stdin.readline()
    out({"type": "result", "subtype": "success", "session_id": session,
         "result": "asked about " + said})
"""


class Asker(Agent, AskUserHookAgentMixin):
    pass


class Asking(AgentCollection):
    asker: Asker
    judge: Agent


@flow(agents=Asking, envs=EnvCollection, params=FlowParams)
async def asking(
    task: str,
    *,
    agents: Asking,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> list[str]:
    said: list[str] = []
    nous.put(Nous("claude/claude-stand-in", then=chain(["opencode/opencode/second"])))

    async def answered(question: AskUserHookParams) -> AskUserHookResult:
        # Asked on the thread the CLI is read on: the judge's session is opened from there.
        judge = agents.judge
        said.append(await judge.run(question.question, session=await judge.spawn()))
        return AskUserHookResult(answer="blue")

    agents.asker.on_ask_user(answered)
    said.append(await agents.asker.run(task, session=await agents.asker.spawn()))
    return said


def test_a_turn_taken_from_a_question_the_cli_asks_keeps_the_runs_nous(
    places: Standins, tmp_path: Path
) -> None:
    places.install("claude", CLAUDE_ASKING)
    places.install("opencode", OPENCODE_NAMING)
    nous.then("claude/claude-stand-in", ["opencode/opencode/first"])

    ran = Runner(
        cast("FlowImpl", asking),
        agents={"asker": "claude/claude-asker", "judge": "claude/claude-stand-in"},
        budget={"cost": 1},
        workspace=tmp_path,
    ).run("go")

    assert ran == ["opencode/first: Which?", "asked about go"]


def test_pursue_missing_effort_raises_failed_missing_and_stop_hook_leaves_goal(
    places: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    places.install("claude", CLAUDE_RUN)
    monkeypatch.setattr(models, "offered", offering(Model("claude-stand-in", ("low",))))
    agent = ClaudeCodeAgent(ClaudeCodeAgentConfig(model="claude-stand-in", effort=""))
    session = agent.new()
    with pytest.raises(Failed) as raised:
        session.pursue("ship", effort="high")
    assert raised.value.fault == "missing"
    assert session.pursue("ship", effort="high", suppress=True) == ""

    seen: list[str] = []

    def stop(occasion: Occasion) -> Verdict:
        seen.append(occasion.prompt)
        if len(seen) == 1:
            return Verdict(refused=True, because="follow-up")
        return Verdict()

    agent.hooks.on(Moment.STOP, stop)
    assert session.pursue("ship", effort="low") == "follow-up"
    assert seen == ["ship", "follow-up"]
    assert places.said("claude") == ["/goal ship", "follow-up"]
