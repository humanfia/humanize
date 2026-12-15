"""Claude Code background replies, driven through the same JSON pipes as a real turn."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from hmz.coganchor import nous
from hmz.coganchor.agents import Budget, Moment, Unrecoverable, Verdict
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    HarnessKind,
    HarnessUnrecoverable,
    OutputSchemaError,
    OutputTokensExceeded,
    flow,
)
from hmz.flows import (
    Budget as FlowBudget,
)
from hmz.harnessdrivers.builtin.claude import claude_agent as driver
from hmz.model.accounts import Provider
from hmz.runtime.flowing import AgentSpec, open_agent, run_flow
from tests.homes import setting
from tests.integration.doubles_agents import Standins, standins

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.coganchor.agents import Occasion

SWITCH = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
CONFIG = driver.ClaudeCodeAgentConfig(model="claude-stand-in", effort="high")
pytestmark = pytest.mark.timeout(20)

CLAUDE = r"""
import time

if "--version" in argv:
    note("version")
    print(os.environ.get("HMZ_TEST_VERSION", "2.1.339 (Claude Code)"))
    sys.exit(0)

session = flags.get("--session-id") or flags.get("--resume")
if not session:
    for line in sys.stdin:
        request = json.loads(line)
        out({"type":"control_response", "response":{"subtype":"success",
             "request_id":request["request_id"],"response":{"models":[
             {"value":"haiku","resolvedModel":"claude-haiku-4-5"}]}}})
    sys.exit(0)
model = flags["--model"]
total = 0

def system(kind, **data):
    out(dict(type="system", subtype=kind, session_id=session, **data))

def user(line):
    data = json.loads(line)
    prompt = data["message"]["content"][0]["text"]
    note(prompt)
    echo = dict(data, isReplay=True)
    if "--replay-user-messages" in argv and prompt == "plain":
        out(echo)
    out(dict(type="command_lifecycle", command_uuid=data["uuid"], state="started"))
    if "--replay-user-messages" in argv and prompt != "plain":
        out(echo)
    return prompt

def assistant(*parts, parent=None, tokens=0):
    message = dict(content=list(parts), model=model)
    if tokens:
        message.update(id="streaming-child", usage=dict(output_tokens=tokens))
    out(dict(type="assistant", parent_tool_use_id=parent, message=message))

def words(text):
    assistant(dict(type="text", text=text))

def launch(task, name="Bash", kind="local_bash", parent=None, moved=False, **extra):
    tool = "use-" + task
    assistant(dict(type="tool_use", name=name, id=tool, input={}), parent=parent)
    fields = dict(task_id=task, run_id="run-"+task, task_type=kind, **extra)
    if not moved:
        system("background_tasks_changed", tasks=[fields])
    system("task_started", tool_use_id=tool, is_backgrounded=not moved, **fields)
    if moved:
        system("task_updated", task_id=task, run_id="run-"+task,
               patch={"is_backgrounded": True})
        system("background_tasks_changed", tasks=[fields])
    out(dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id=tool)])))

def end(task):
    system("task_notification", task_id=task, run_id="run-"+task, status="completed")
    system("background_tasks_changed", tasks=[])

def origin(task):
    return dict(kind="task-notification", producer="session-task", runId="run-"+task)

def result(text, task="", cost=3, **data):
    global total
    total += cost
    if task:
        data["origin"] = origin(task)
    out(dict(type="result", subtype="success", result=text,
             modelUsage={model: dict(outputTokens=total)}, **data))

for line in sys.stdin:
    if json.loads(line)["type"] == "control_request":
        continue
    prompt = user(line)
    system("init", model=model)
    if prompt == "plain":
        result("plain")
        continue
    if prompt == "collect":
        end("foreign")
        result("next")
        continue
    if prompt == "others":
        launch("child", parent="subagent")
        launch("nested", parent_task_id="parent")
        launch("subtask", owned_by_subagent=True)
        launch("recurring", ambient=True)
        launch("watch", name="Monitor", persistent=True)
        launch("scheduled", "CronCreate")
        launch("other", kind="workflow")
        launch("mcp", kind="mcp")
        system("background_tasks_changed", tasks=[
            dict(task_id="existing", task_type="local_bash")])
        result("no wait")
        continue
    if prompt == "agent":
        launch("a", "Agent", "local_agent")
        assistant(parent="use-a", tokens=4)
        words("launched")
        result("launched", cost=2)
        assistant(parent="use-a", tokens=7)
        words("still working")
        end("a")
        result("done", "a", cost=10)
        continue
    if prompt in ("batch", "mixed-batch"):
        launch("a")
        if prompt == "batch":
            launch("b", moved=True)
        result("started")
        end("a")
        end("b")
        result("", "a", cost=0, num_turns=0)
        result("both done", "b")
        continue
    launch("a", "Monitor" if prompt in ("monitor", "watch-worker") else "Bash")
    if prompt == "self-stop":
        assistant(dict(type="tool_use", name="TaskStop", id="stop", input={"task_id":"a"}))
        end("a")
        out(dict(type="user", tool_use_result={"task_id":"a"},
                 message=dict(content=[dict(type="tool_result",tool_use_id="stop")])))
        result("stopped by Claude")
        continue
    if prompt == "fold":
        end("a")
        out(dict(type="user", isReplay=True, origin=origin("a"), message=dict(content=[])))
        result("already answered")
        continue
    if prompt == "timeout":
        launch("b")
    words("early")
    result("early")
    if prompt in ("cut", "cut-live", "timeout", "silent", "grace", "early-exit"):
        if prompt == "cut-live":
            assistant(parent="use-a", tokens=4)
        if prompt == "timeout":
            import threading
            def beat():
                while True:
                    time.sleep(.02)
                    system("task_progress", task_id="a")
            threading.Thread(target=beat, daemon=True).start()
        words("holding")
        for control in sys.stdin:
            req = json.loads(control)["request"]
            assert req["subtype"] == "stop_task"
            note("stop " + req["task_id"])
            if req["task_id"] == "a":
                end("a")
                if prompt == "early-exit":
                    sys.exit(0)
                if prompt == "grace":
                    result("stopped", "a")
                    break
        continue
    if prompt in ("failure", "ceiling"):
        words("partial")
        result("failed turn", is_error=True,
               stop_reason="max_tokens" if prompt == "ceiling" else "end_turn")
        continue
    if prompt == "steer":
        words("holding")
        user(sys.stdin.readline())
        end("a")
        result("the word alone")
    elif prompt == "new":
        end("a")
        launch("b")
        result("now b", "a")
        end("b")
        result("finished b", "b")
        continue
    elif prompt == "watch-worker":
        launch("b")
        end("a")
        result("progress", origin=dict(kind="task-notification", producer="session-task"))
        result("watch finished", "a")
        end("b")
        result("finished b", "b")
        continue
    elif prompt == "unrelated":
        launch("foreign")
        result("alarm", origin=dict(kind="scheduled-trigger"))
        end("a")
        result("wrong wakeup", "old")
    elif prompt == "foreign-agent":
        launch("foreign", "Agent", "local_agent")
        result("alarm", origin=dict(kind="scheduled-trigger"))
        end("a")
    elif prompt == "slow":
        time.sleep(1.5)
        end("a")
    else:
        end("a")
    if prompt == "shape":
        result("", "a", structured_output={"value":"late"}, stop_reason="tool_use")
    else:
        result("late", "a")
"""


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    cli = standins(tmp_path, monkeypatch, SWITCH)
    monkeypatch.setenv(SWITCH, "0")
    monkeypatch.setattr(driver, "BACKGROUND_WAIT", 5)
    monkeypatch.setattr(driver, "BACKGROUND_CLEANUP", 0.5)
    cli.install("claude", CLAUDE)
    return cli


@pytest.mark.parametrize(
    ("daemon", "account", "expected"),
    [
        (None, None, "1"),
        ("1", None, "1"),
        ("", None, "1"),
        ("unknown", None, "1"),
        ("off", "1", "1"),
        ("1", "nO", "nO"),
        ("0", None, "0"),
        ("FaLsE", None, "FaLsE"),
        ("OFF", None, "OFF"),
    ],
)
def test_only_an_explicit_false_opts_in(
    claude: Standins,
    monkeypatch: pytest.MonkeyPatch,
    daemon: str | None,
    account: str | None,
    expected: str,
) -> None:
    if daemon is None:
        monkeypatch.delenv(SWITCH)
    else:
        monkeypatch.setenv(SWITCH, daemon)
    agent = driver.ClaudeCodeAgent(CONFIG)
    if account is not None:
        held = Provider(
            "claude", "work", way="env", env={SWITCH: account}, args=("--wrapped",)
        )
        monkeypatch.setattr(agent, "node", lambda: held)
    enabled = expected != "1"
    assert agent.new()("monitor") == ("late" if enabled else "early")
    assert claude.said() == (["version", "monitor"] if enabled else ["monitor"])
    for call in claude.calls():
        assert call.env[SWITCH] == expected
        assert ("--wrapped" in call.argv) == (account is not None)
    launch = claude.calls()[-1]
    assert ("--replay-user-messages" in launch.argv) == enabled
    assert "--permission-mode" not in launch.argv


@pytest.mark.parametrize("version", ["2.1.338 (Claude Code)", "unknown", ""])
def test_refuses_an_incompatible_launch(
    claude: Standins, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    monkeypatch.setenv("HMZ_TEST_VERSION", version)
    with pytest.raises(Unrecoverable, match=rf"2\.1\.339.*{SWITCH}=1"):
        driver.ClaudeCodeAgent(CONFIG).new()("plain")
    assert claude.said() == ["version"]


@pytest.mark.parametrize(
    ("prompt", "answer", "tokens"),
    [
        ("others", "no wait", 3),
        ("batch", "both done", 6),
        ("mixed-batch", "both done", 6),
        ("new", "finished b", 9),
        ("watch-worker", "finished b", 12),
        ("fold", "already answered", 3),
        ("self-stop", "stopped by Claude", 3),
        ("unrelated", "late", 12),
        ("slow", "late", 6),
    ],
)
def test_only_its_own_work_extends_a_turn(
    claude: Standins, prompt: str, answer: str, tokens: int
) -> None:
    setting("watchdog", value=1)
    agent = driver.ClaudeCodeAgent(CONFIG)
    session = agent.new()
    events = list(session.stream(prompt))
    assert [e.text for e in events if e.kind == "result"] == [answer]
    assert events[-1].tokens == {CONFIG.model: tokens}
    assert (
        events[-1].spent.output
        == session.spent().output
        == agent.spent().output
        == tokens
    )
    assert session("plain") == "plain"
    assert session.spent().output == tokens + 3
    assert claude.said() == ["version", prompt, "plain"]


def test_a_word_during_the_wait_does_not_answer_a_task(claude: Standins) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    session = agent.new()
    texts: list[str] = []
    for event in session.stream("steer"):
        if event.kind == "text":
            texts.append(event.text)
            if event.text == "holding":
                assert session.spent().output == agent.spent().output == 3
                session.interject("also this")
        if event.kind == "result":
            assert event.text == "late"
            assert (
                event.spent.output
                == session.spent().output
                == agent.spent().output
                == 9
            )
    assert texts == ["early", "holding"]
    assert claude.said() == ["version", "steer", "also this"]


def test_a_live_child_spans_the_first_result(claude: Standins) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    stopped: list[str] = []
    agent.hooks.on(
        Moment.SUBAGENT_STOP, lambda occasion: stopped.append(occasion.under)
    )
    session = agent.new()
    for event in session.stream("agent"):
        if event.text == "still working":
            assert stopped == []
            assert session.spent().output == agent.spent().output == 7
        if event.kind == "result":
            assert event.text == "done"
            assert stopped == ["use-a"]
            assert (
                event.spent.output
                == session.spent().output
                == agent.spent().output
                == 12
            )


def test_an_unrelated_agent_ends_without_extending_the_turn(claude: Standins) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    started: list[str] = []
    stopped: list[str] = []
    agent.hooks.on(Moment.SUBAGENT_START, lambda event: started.append(event.under))
    agent.hooks.on(Moment.SUBAGENT_STOP, lambda event: stopped.append(event.under))
    session = agent.new()
    assert session("foreign-agent") == "late"
    assert started == ["use-foreign"]
    assert stopped == []
    assert session("collect") == "next"
    assert stopped == started


@pytest.mark.parametrize("action", ["close", "interrupt"])
@pytest.mark.parametrize(("prompt", "tokens"), [("cut", 3), ("cut-live", 7)])
def test_cutting_the_wait_does_not_repeat_the_prompt(
    claude: Standins, action: str, prompt: str, tokens: int
) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    session = agent.new()
    for event in session.stream(prompt):
        if event.text == "holding":
            if action == "close":
                session.close()
            else:
                session.interrupt(why="enough")
        if event.kind == "result":
            assert event.tokens == {CONFIG.model: tokens}
            assert (
                event.spent.output
                == session.spent().output
                == agent.spent().output
                == tokens
            )
    assert claude.said().count(prompt) == 1


def test_a_hard_budget_can_cut_the_wait(claude: Standins) -> None:
    session = driver.ClaudeCodeAgent(CONFIG).new()
    session.budget = Budget(output=3, when="immediately", then="fail")
    with pytest.raises(Unrecoverable, match="turn cut off"):
        session("cut")
    assert claude.said().count("cut") == 1


@pytest.mark.parametrize(
    ("prompt", "why"),
    [
        ("timeout", "unconfirmed stop for b"),
        ("silent", "no final answer"),
        ("early-exit", "no final answer"),
        ("grace", ""),
    ],
)
def test_deadline_even_without_watchdog_or_with_heartbeats(
    claude: Standins, monkeypatch: pytest.MonkeyPatch, prompt: str, why: str
) -> None:
    setting("watchdog", value=0)
    monkeypatch.setattr(driver, "BACKGROUND_WAIT", 0.15)
    session = driver.ClaudeCodeAgent(CONFIG).new()
    if why:
        with pytest.raises(Unrecoverable, match=why):
            session(prompt)
    else:
        assert session(prompt) == "stopped"
    assert claude.said() == ["version", prompt, "stop a"] + (
        ["stop b"] if prompt == "timeout" else []
    )


def test_a_stop_hook_does_not_restart_the_wait(
    claude: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(driver, "BACKGROUND_WAIT", 0.15)
    agent = driver.ClaudeCodeAgent(CONFIG)

    def again(occasion: Occasion) -> Verdict | None:
        if occasion.again:
            return None
        # The turn's deadline has already fired. A fresh wait would hang.
        monkeypatch.setattr(driver, "BACKGROUND_WAIT", 60)
        return Verdict(refused=True, because="grace")

    agent.hooks.on(Moment.STOP, again)
    assert agent.new()("grace") == "stopped"
    assert claude.said() == ["version", "grace", "stop a", "grace", "stop a"]


def test_a_failed_turn_or_a_ceiling_abandons_its_work(claude: Standins) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    nous.retrying(agent.spec, 2, "constant", 0)
    session = agent.new()
    with pytest.raises(Unrecoverable, match="failed turn"):
        session("failure")
    assert claude.said().count("failure") == 1
    assert session("ceiling") == "partial"
    assert session("plain") == "plain"
    assert claude.said() == ["version", "failure", "ceiling", "plain"]


class Workers(AgentCollection):
    worker: Agent


class Shape(BaseModel):
    value: str


@flow(agents=Workers, envs=EnvCollection, params=FlowParams)
async def waiting(
    task: str,
    *,
    agents: Workers,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> None:
    worker = agents.worker
    session = await worker.spawn()
    value = await worker.run("shape", session=session, output_schema=Shape)
    assert value == Shape(value="late")
    assert session.usage.output_tokens == 6
    with pytest.raises(OutputSchemaError):
        await worker.run("invalid", session=session, output_schema=Shape)
    with pytest.raises(HarnessUnrecoverable, match="failed turn"):
        await worker.run("failure", session=session)
    assert await worker.run("ceiling", session=session) == "partial"
    with pytest.raises(HarnessUnrecoverable, match="unconfirmed stop for b"):
        await worker.run("timeout", session=session)
    with pytest.raises(OutputTokensExceeded):
        await worker.run(
            "cut", session=session, budget=FlowBudget(output_tokens=3, graceful=False)
        )
    before = session.usage.output_tokens
    pending = asyncio.create_task(worker.run("cut", session=session))
    # The flow sees a public usage counter, with no event on a change.
    while session.usage.output_tokens == before and not pending.done():  # noqa: ASYNC110
        await asyncio.sleep(0.01)
    assert session.usage.output_tokens == before + 3
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending


async def test_the_flow_sees_the_last_answer_and_can_cancel_the_wait(
    claude: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(driver, "BACKGROUND_WAIT", 0.5)
    spec = AgentSpec("worker", HarnessKind.CLAUDE, "", "claude-haiku-4-5", "", "claude")
    await run_flow(
        waiting,
        "go",
        agents={"worker": open_agent(spec)},
        envs={},
        params={},
        budget=FlowBudget(cost=1),
    )
    assert claude.said().count("cut") == 2
