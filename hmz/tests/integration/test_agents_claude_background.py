"""Claude Code background replies, driven through the same JSON pipes as a real turn."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from hmz.coganchor import nous
from hmz.coganchor.agents import Budget, Failed, Moment, Unrecoverable, Verdict
from hmz.coganchor.agents.session_process import StreamSessionBase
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
from hmz.flows.hooks import StopHookParams, StopHookResult
from hmz.harnessdrivers.builtin.claude import claude_agent as driver
from hmz.harnessdrivers.builtin.claude import claude_reading
from hmz.harnessdrivers.builtin.claude.background import Background
from hmz.model.accounts import Provider
from hmz.model.budget import Counting
from hmz.runtime.flowing import AgentSpec, open_agent, run_flow
from tests.homes import setting
from tests.integration.doubles_agents import Standins, standins

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

    from hmz.coganchor.agents import Occasion, Usage

SWITCH = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
CONFIG = driver.ClaudeCodeAgentConfig(model="claude-stand-in", effort="high")
# A turn here runs a stand-in Python program, and the flow tests run several: a test of the
# module takes 9 to 13 s of a loaded CI runner's 8 workers on 4 vCPUs, and its timeout ends the
# worker itself (the run's `--timeout-method=thread`), so it is far past what a test takes.
pytestmark = pytest.mark.timeout(60)

CLAUDE = r"""
import time

if "--version" in argv:
    note("version")
    if os.environ.get("HMZ_TEST_VERSION_EXIT"):
        print(os.environ.get("HMZ_TEST_VERSION_SAYS", ""), file=sys.stderr, end="")
        sys.exit(int(os.environ["HMZ_TEST_VERSION_EXIT"]))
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
if model == "claude-gone":
    sys.exit("claude: no such model")
# Claude writes a conversation's totals down, and a process resuming it goes on from them.
kept = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
kept = kept / "projects" / "here" / f"{session}.jsonl"
totals = {}
if "--resume" in flags and kept.exists():
    totals = json.loads(kept.read_text().splitlines()[-1])["modelUsage"]

def system(kind, **data):
    if kind == "init":
        data = {"served_by_anthropic": True, "apiKeySource": "none", **data}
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

def assistant(*parts, parent=None, tokens=0, named="streaming-child", inputs=0, cached=0,
              on=None):
    message = dict(content=list(parts), model=on or model)
    if tokens:
        message.update(id=named, usage=dict(output_tokens=tokens, input_tokens=inputs,
                                            cache_read_input_tokens=cached))
    out(dict(type="assistant", parent_tool_use_id=parent, message=message))

def streamed(parent, named, inputs, output, cached=0, on=None, closed=None):
    # A subagent's request as the stream shows it: its start, with its prompt and what it had
    # written then, and -- once it has finished -- the delta that closes it, with its output.
    usage = dict(input_tokens=inputs, output_tokens=output, cache_read_input_tokens=cached)
    out(dict(type="stream_event", parent_tool_use_id=parent, event=dict(
        type="message_start", message=dict(id=named, model=on or model, usage=usage))))
    if closed is not None:
        out(dict(type="stream_event", parent_tool_use_id=parent, event=dict(
            type="message_delta", usage=dict(output_tokens=closed))))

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

EVENT = dict(kind="task-notification", producer="session-task")
REPLAYS = "--replay-user-messages" in argv

def expire(task):
    system("task_notification", task_id=task, run_id="run-"+task, status="stopped")
    system("background_tasks_changed", tasks=[])

def rerun(task, tool):
    again = dict(task_id=task, run_id="run-"+task+"2", task_type="local_agent")
    system("background_tasks_changed", tasks=[again])
    system("task_started", tool_use_id=tool, is_backgrounded=True, **again)
    return again

def spend(cost, inputs=0, cached=0, on=None):
    # What a request that finished cost, in the totals of the model Claude names it by.
    one = totals.setdefault(on or model, dict(outputTokens=0, inputTokens=0,
                                              cacheReadInputTokens=0))
    one["outputTokens"] += cost
    one["inputTokens"] += inputs
    one["cacheReadInputTokens"] += cached

def result(text, task="", cost=3, inputs=0, on=None, **data):
    spend(cost, inputs, on=on)
    if task:
        data["origin"] = origin(task)
    kept.parent.mkdir(parents=True, exist_ok=True)
    with kept.open("a") as written:
        written.write(json.dumps(dict(type="cost-state", modelUsage=totals)) + "\n")
    out(dict(type="result", subtype="success", result=text,
             modelUsage={named: dict(usage) for named, usage in totals.items()}, **data))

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
    if prompt == "send":
        launch("a", "Agent", "local_agent")
        result("launched", cost=2)
        end("a")
        assistant(dict(type="tool_use", name="SendMessage", id="use-send", input={}))
        again = rerun("a", "use-send")
        out(dict(type="user", message=dict(content=[
            dict(type="tool_result", tool_use_id="use-send")])))
        result("sent", "a")
        system("task_notification", status="completed", **again)
        system("background_tasks_changed", tasks=[])
        result("resumed", origin=dict(EVENT, runId="run-a2"))
        continue
    if prompt in ("paused", "paused-stop"):
        launch("a", "Agent", "local_agent")
        result("launched", cost=2)
        child = dict(task_id="child", run_id="run-child", task_type="local_bash",
                     parent_task_id="a", owned_by_subagent=True)
        system("task_started", tool_use_id="use-child", is_backgrounded=True, **child)
        system("task_notification", task_id="a", run_id="run-a", status="completed")
        system("background_tasks_changed", tasks=[child], waiting_task_ids=["a"])
        words("interim")
        result("interim", "a")
        if prompt == "paused-stop":
            assistant(dict(type="tool_use", name="TaskStop", id="stop", input={}))
            system("background_tasks_changed", tasks=[child])
            system("task_notification", status="stopped", **child)
            system("background_tasks_changed", tasks=[])
            out(dict(type="user", tool_use_result={"task_id": "a"},
                     message=dict(content=[dict(type="tool_result", tool_use_id="stop")])))
            result("after the stop")
            continue
        system("task_notification", status="completed", **child)
        system("background_tasks_changed", tasks=[], waiting_task_ids=["a"])
        again = rerun("a", "use-a")
        system("task_notification", status="completed", **again)
        system("background_tasks_changed", tasks=[])
        result("final", origin=dict(EVENT, runId="run-a2"))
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
    watch = ("monitor", "watch-worker", "expire", "expire-fold", "expire-two", "expire-word")
    launch("a", "Monitor" if prompt in watch else "Bash")
    if prompt in ("expire-two", "expire-mix"):
        launch("b", "Monitor")
    if prompt == "self-stop":
        assistant(dict(type="tool_use", name="TaskStop", id="stop", input={"task_id":"a"}))
        end("a")
        out(dict(type="user", tool_use_result={"task_id":"a"},
                 message=dict(content=[dict(type="tool_result",tool_use_id="stop")])))
        result("stopped by Claude")
        continue
    if prompt == "fold":
        end("a")
        if REPLAYS:
            out(dict(type="user", isReplay=True, origin=origin("a"),
                     message=dict(content=[])))
        result("already answered")
        continue
    if prompt == "expire-fold":
        expire("a")
        if REPLAYS:
            out(dict(type="user", isReplay=True, origin=EVENT, message=dict(content=(
                "<task-notification><task-id>a</task-id><event>[Monitor expired]"
                "</event></task-notification>"))))
        result("expiry folded in")
        continue
    if prompt == "timeout":
        launch("b")
    held = ("cut-short", "cut-tool", "cut-cache", "cut-even", "cut-models", "cut-renamed",
            "cut-spelled", "cut-releases", "cut-fits", "cut-moved", "cut-whole",
            "cut-gateway", "cut-unsaid", "cut-unheard", "cut-long", "cut-crowded",
            "cut-routed", "cut-undated", "cut-launched", "cut-launched-unheard")
    if prompt in held:
        reply, total = dict(inputs=10), dict(inputs=10)  # the reply below and its result
        # Each request is metered at its prompt and its first output token as it starts,
        # and the result counts those that finished: the reply's 10 and 3 among them.
        if prompt in ("cut-short", "cut-tool"):
            # A subagent's first request (10 in, 8 out) finishes and, for cut-short, its
            # second is still being written; for cut-tool, the first awaits its tool.
            streamed("use-a", "first", 10, 1, closed=8)
            if prompt == "cut-short":
                out(dict(type="user", parent_tool_use_id="use-a", message=dict(content=[
                    dict(type="tool_result", tool_use_id="child-tool")])))
                streamed("use-a", "second", 10, 4)
            spend(8, 10)
        elif prompt == "cut-cache":
            # b's request, 1 in and 10 read from the cache, is done (8 out) and awaits its
            # tool; c's 11 are still being written.
            streamed("use-b", "b1", 1, 1, cached=10, closed=8)
            streamed("use-c", "c1", 11, 1)
            spend(8, 1, cached=10)
        elif prompt == "cut-even":
            # b's and c's 11 are done (8 out each) and await their tools; d's 22 are still
            # being written.
            streamed("use-b", "b1", 11, 1, closed=8)
            streamed("use-c", "c1", 11, 1, closed=8)
            streamed("use-d", "d1", 22, 1)
            spend(16, 22)
        elif prompt == "cut-spelled":
            # b's 10 on this model are still being written; the reply, done, is spelled with
            # its release, and its total without.
            streamed("use-b", "b1", 10, 4)
            reply, total = dict(inputs=5, on=model + "-20260101"), dict(inputs=5)
        elif prompt in ("cut-fits", "cut-whole"):
            # On two releases: b's 10 on the older are done (3 out), c's 10 on the newer are
            # still being written, and the reply, naming neither, is totalled on the newer --
            # 5 in for cut-fits, 12 for cut-whole.
            streamed("use-b", "b1", 10, 1, on=model + "-20250101", closed=3)
            streamed("use-c", "c1", 10, 4, on=model + "-20260101")
            spend(3, 10, on=model + "-20250101")
            inputs, cost = (5, 3) if prompt == "cut-fits" else (12, 5)
            reply = dict(inputs=inputs)
            total = dict(inputs=inputs, cost=cost, on=model + "-20260101")
        elif prompt == "cut-unheard":
            # A request the stream never showed (20 in, 3 out), finished; c's 10 still being
            # written, as the stream says.
            spend(3, 20)
            streamed("use-c", "c1", 10, 1)
        elif prompt == "cut-long":
            # c's long request on the newer release (240 in) said only as an event: whether
            # it is done, and what it came to, the stream does not say.
            assistant(parent="use-c", tokens=1, named="c1", inputs=240, on=model + "-20260101")
            spend(10, 240, on=model + "-20260101")
        elif prompt == "cut-crowded":
            # Two requests and a finished child whose tool still runs, every one naming the
            # undated model, totalled on two releases.
            assistant(dict(type="text", text="w"), tokens=1, named="r1", inputs=6)
            assistant(dict(type="text", text="w"), tokens=1, named="r2", inputs=5)
            streamed("use-b", "b1", 4, 1, closed=1)
            spend(1, 6, on=model + "-20250101")
            spend(2, 9, on=model + "-20260101")
        elif prompt == "cut-undated":
            # c's 10 still being written under the undated name, every total a release's.
            streamed("use-c", "c1", 10, 1)
            reply = dict(inputs=10, on=model + "-20260101")
            total = dict(inputs=10, on=model + "-20260101")
        elif prompt in ("cut-launched", "cut-launched-unheard"):
            # c's first request starts, and only then is c's launch receipted: it runs on.
            # For cut-launched-unheard, a request the stream never showed (20 in, 3 out).
            assistant(dict(type="tool_use", name="Agent", id="use-c", input={}))
            streamed("use-c", "c1", 10, 1)
            out(dict(type="user", tool_use_result=dict(status="async_launched"),
                     message=dict(content=[dict(type="tool_result", tool_use_id="use-c")])))
            if prompt == "cut-launched-unheard":
                spend(3, 20)
        elif prompt == "cut-routed":
            # The reply under the name the endpoint gives the agent's routed model.
            reply = dict(inputs=10, on=model.rsplit("/", 1)[-1])
        elif prompt == "cut-unsaid":
            # c's 11 are being written, or are done: the stream says neither.
            assistant(parent="use-c", tokens=1, named="c1", inputs=11)
        elif prompt == "cut-gateway":
            # The reply, finished, under a name no total gives.
            reply = dict(inputs=10, on="routed")
        elif prompt == "cut-moved":
            # The reply is totalled on a release, the total under its own name standing still.
            total = dict(inputs=10, on=model + "-20260101")
        elif prompt == "cut-releases":
            # A request on one release nothing told of, and the reply's total on another:
            # the reply names neither, as Claude's name for both.
            spend(2, 0, on=model + "-20250101")
            total = dict(inputs=10, on=model + "-20260101")
        else:
            # b's 11 on Haiku are done (8 out); c's 11 on this model are still being
            # written. For cut-renamed, Claude's totals name Haiku otherwise.
            streamed("use-b", "b1", 11, 1, on="claude-haiku-4-5-20251001", closed=8)
            streamed("use-c", "c1", 11, 1)
            spend(8, 11, on="claude-haiku-4-5" if prompt == "cut-renamed"
                  else "claude-haiku-4-5-20251001")
        # The reply as the stream shows it, closing on its output.
        streamed(None, "reply", reply["inputs"], 1, on=reply.get("on"),
                 closed=total.get("cost", 3))
        assistant(dict(type="text", text="early"), tokens=1, named="reply", **reply)
        result("early", **total)
    else:
        words("early")
        result("early")
    if prompt in ("cut", "cut-live", *held, "timeout", "silent", "grace", "early-exit"):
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
    if prompt in ("failure", "ceiling", "failure-child"):
        words("partial")
        if prompt == "failure-child":
            # A child on another model still writing as the turn fails: the failure's totals
            # leave its request out, and those Claude writes down as it ends have it.
            assistant(parent="use-a", tokens=4, inputs=10, on="claude-dear")
        result("failed turn", is_error=True,
               stop_reason="max_tokens" if prompt == "ceiling" else "end_turn")
        if prompt == "failure-child":
            for control in sys.stdin:
                pass
            spend(4, 10, on="claude-dear")
            with kept.open("a") as written:
                written.write(json.dumps(dict(type="cost-state", modelUsage=totals)) + "\n")
            sys.exit(0)
        continue
    if prompt == "steer":
        words("holding")
        user(sys.stdin.readline())
        end("a")
        result("the word alone")
    elif prompt == "expire-word":
        # A word, then the expiry, wait while Claude is busy: it answers them in that order,
        # the word with no origin at all.
        words("holding")
        user(sys.stdin.readline())
        expire("a")
        system("init", model=model)
        result("the word alone")
        system("init", model=model)
        result("late", origin=EVENT)
        continue
    elif prompt == "new":
        end("a")
        launch("b")
        result("now b", "a")
        end("b")
        result("finished b", "b")
        continue
    elif prompt == "expire":
        # The expiry lands while an earlier Monitor event is being answered, and is
        # answered in a turn of its own. Neither answer carries a runId.
        system("init", model=model)
        expire("a")
        result("event answered", origin=EVENT)
        system("init", model=model)
        result("expiry answered", origin=EVENT)
        continue
    elif prompt in ("expire-two", "expire-mix"):
        # Both end while Claude is busy, and it takes them one turn at a time.
        if prompt == "expire-two":
            expire("a")
        else:
            end("a")
        expire("b")
        system("init", model=model)
        if prompt == "expire-two":
            result("a answered", origin=EVENT)
        else:
            result("a answered", "a")
        system("init", model=model)
        result("b answered", origin=EVENT)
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
    monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 5)
    monkeypatch.setattr(claude_reading, "BACKGROUND_CLEANUP", 0.5)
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
    request: pytest.FixtureRequest,
    daemon: str | None,
    account: str | None,
    expected: str,
) -> None:
    if account is not None:
        # A turn under a named account is supervised, on linux alone: asked here, in the
        # test's own places, and not as the module is imported.
        request.getfixturevalue("supervised")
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


@pytest.mark.parametrize(
    "probe",
    [
        {"HMZ_TEST_VERSION": "2.1.338 (Claude Code)"},
        {"HMZ_TEST_VERSION": "unknown"},
        {"HMZ_TEST_VERSION": ""},
        # A failure nothing classifies is an unreadable version.
        {"HMZ_TEST_VERSION_EXIT": "2"},
    ],
)
def test_refuses_an_incompatible_launch(
    claude: Standins, monkeypatch: pytest.MonkeyPatch, probe: dict[str, str]
) -> None:
    for name, value in probe.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(Unrecoverable, match=rf"2\.1\.339.*{SWITCH}=1"):
        driver.ClaudeCodeAgent(CONFIG).new()("plain")
    assert claude.said() == ["version"]


def test_a_probe_that_cannot_start_fails_as_the_launch_would(
    claude: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HMZ_TEST_VERSION_EXIT", "1")
    monkeypatch.setenv(
        "HMZ_TEST_VERSION_SAYS",
        "bwrap: Can't create file at /dev/null: Permission denied",
    )
    with pytest.raises(Failed, match="Can't create file at /dev/null") as failed:
        driver.ClaudeCodeAgent(CONFIG).new()("plain")
    assert failed.value.fault == "sandboxed"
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
        ("expire", "expiry answered", 9),
        ("expire-fold", "expiry folded in", 3),
        ("expire-two", "b answered", 9),
        ("expire-mix", "b answered", 9),
        ("send", "resumed", 8),
        ("paused", "final", 8),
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


@pytest.mark.parametrize("prompt", ["steer", "expire-word"])
def test_a_word_during_the_wait_does_not_answer_a_task(
    claude: Standins, prompt: str
) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    session = agent.new()
    texts: list[str] = []
    for event in session.stream(prompt):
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
    assert claude.said() == ["version", prompt, "also this"]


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
            # The reply's own two, which the held result counts and no message said, beside
            # the seven the child has written so far.
            assert session.spent().output == agent.spent().output == 9
        if event.kind == "result":
            assert event.text == "done"
            assert stopped == ["use-a"]
            assert (
                event.spent.output
                == session.spent().output
                == agent.spent().output
                == 12
            )


@pytest.mark.parametrize("prompt", ["paused", "paused-stop"])
def test_a_paused_agent_stops_at_its_real_end(claude: Standins, prompt: str) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    stopped: list[str] = []
    agent.hooks.on(
        Moment.SUBAGENT_STOP, lambda occasion: stopped.append(occasion.under)
    )
    for event in agent.new().stream(prompt):
        if event.text == "interim":
            assert stopped == []
    assert stopped == ["use-a"]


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


@pytest.mark.parametrize(
    ("prompt", "spent", "metered", "tokens", "exact"),
    [
        # The second request's 10 and its first four tokens are still being written, as the
        # stream says: held back, and counted on as reported -- and, the turn cut off before
        # any end said what that request came to, not exact.
        ("cut-short", (30, 0, 15), (30, 0, 15), {CONFIG.model: 45}, False),
        # The first request is done, its tool still running: nothing held back, and exact.
        ("cut-tool", (20, 0, 11), (20, 0, 11), {CONFIG.model: 31}, True),
        ("cut-cache", (22, 10, 12), (22, 10, 12), {CONFIG.model: 44}, False),
        ("cut-even", (54, 0, 20), (54, 0, 20), {CONFIG.model: 74}, False),
        # Told apart by model, and by a model the totals spell otherwise.
        (
            "cut-models",
            (32, 0, 12),
            (32, 0, 12),
            {CONFIG.model: 25, "claude-haiku-4-5-20251001": 19},
            False,
        ),
        (
            "cut-renamed",
            (32, 0, 12),
            (32, 0, 12),
            {CONFIG.model: 25, "claude-haiku-4-5": 19},
            False,
        ),
        # One model's two spellings are one model: the one still being written held back.
        ("cut-spelled", (15, 0, 7), (15, 0, 7), {CONFIG.model: 22}, False),
        # A reply whose name two releases' totals could be: the totals charged, and not
        # exact -- a surcharge on it would have had no release to go to.
        (
            "cut-releases",
            (10, 0, 5),
            (10, 0, 5),
            {f"{CONFIG.model}-20250101": 2, f"{CONFIG.model}-20260101": 13},
            False,
        ),
        (
            "cut-fits",
            (25, 0, 10),
            (25, 0, 10),
            {f"{CONFIG.model}-20250101": 13, f"{CONFIG.model}-20260101": 22},
            False,
        ),
        (
            "cut-whole",
            (32, 0, 12),
            (32, 0, 12),
            {f"{CONFIG.model}-20250101": 13, f"{CONFIG.model}-20260101": 31},
            False,
        ),
        # A finished reply under a name no total gives: the totals charged, and not exact.
        ("cut-gateway", (10, 0, 3), (10, 0, 3), {CONFIG.model: 13}, False),
        # A child the stream neither showed closing nor showed being written: only the
        # totals charged, and not exact. What it reported still crossed the wire.
        ("cut-unsaid", (10, 0, 3), (21, 0, 4), {CONFIG.model: 13}, False),
        # A request the stream never showed, finished: the totals hold it, and not exactly,
        # under every line there is too. The one still being written is held back.
        ("cut-unheard", (40, 0, 7), (40, 0, 7), {CONFIG.model: 47}, False),
        # Held back under the undated name while every total is a release's: which release
        # it is, and so what it costs, is not known.
        (
            "cut-undated",
            (20, 0, 4),
            (20, 0, 4),
            {f"{CONFIG.model}-20260101": 13, CONFIG.model: 11},
            False,
        ),
        # A launch receipted after its first request started: the request is still being
        # written, and held back, so not exact once the turn is cut off. Beside a request the
        # stream never showed, not exact either.
        ("cut-launched", (20, 0, 4), (20, 0, 4), {CONFIG.model: 24}, False),
        ("cut-launched-unheard", (40, 0, 7), (40, 0, 7), {CONFIG.model: 47}, False),
        # A long request said only as an event: whether it is done is not known. The meters,
        # which read what crossed the wire, count it as reported and as the total says it.
        (
            "cut-long",
            (250, 0, 13),
            (490, 0, 14),
            {f"{CONFIG.model}-20260101": 250, CONFIG.model: 13},
            False,
        ),
        # Requests and a finished child, every name one either release could be.
        (
            "cut-crowded",
            (25, 0, 6),
            (25, 0, 6),
            {
                f"{CONFIG.model}-20250101": 7,
                f"{CONFIG.model}-20260101": 11,
                CONFIG.model: 13,
            },
            False,
        ),
    ],
)
def test_a_held_reply_carries_what_subagents_are_still_writing(
    claude: Standins,
    prompt: str,
    spent: tuple[int, int, int],
    metered: tuple[int, int, int],
    tokens: dict[str, int],
    exact: bool,
) -> None:
    agent = driver.ClaudeCodeAgent(CONFIG)
    session = agent.new()
    told: list[bool] = []
    session.bills(
        lambda _: (
            lambda _charged, counting, _billing: told.append(counting is Counting.EXACT)
        )
    )
    for event in session.stream(prompt):
        if event.text == "holding":
            session.interrupt(why="enough")
        if event.kind == "result":
            assert _kinds(event.spent) == spent
            assert event.tokens == tokens
    assert _kinds(session.spent()) == _kinds(agent.spent()) == metered
    assert told[-1] is exact


def test_a_gateways_name_for_the_routed_model_it_is_bound_to_is_that_model(
    claude: Standins,
) -> None:
    agent = driver.ClaudeCodeAgent(
        driver.ClaudeCodeAgentConfig(model="hosting/deepseek-v4-pro", effort="high")
    )
    session = agent.new()
    told: list[bool] = []
    session.bills(
        lambda _: (
            lambda _charged, counting, _billing: told.append(counting is Counting.EXACT)
        )
    )
    for event in session.stream("cut-routed"):
        if event.text == "holding":
            session.interrupt(why="enough")
        if event.kind == "result":
            assert _kinds(event.spent) == (10, 0, 3)
    # The reply said `deepseek-v4-pro`, the totals `hosting/deepseek-v4-pro`: one model, and
    # nothing held back from a held result for want of telling them apart.
    assert _kinds(session.spent()) == (10, 0, 3)
    assert told[-1] is True


def test_a_reply_under_a_name_whose_total_stood_still_goes_against_its_release(
    claude: Standins,
) -> None:
    session = driver.ClaudeCodeAgent(CONFIG).new()
    session("plain")  # three tokens totalled under the model's own name
    for event in session.stream("cut-moved"):
        if event.text == "holding":
            session.interrupt(why="enough")
        if event.kind == "result":
            assert _kinds(event.spent) == (10, 0, 3)
    assert _kinds(session.spent()) == (10, 0, 6)


def _kinds(spent: Usage) -> tuple[float, float, float]:
    return spent.input, spent.get("cache_read", 0.0), spent.output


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
    monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 0.15)
    # What a stand-in confirms of the stops it is sent is confirmed within this, and the one
    # that never confirms is waited out for it: room for the one that does on a loaded host.
    monkeypatch.setattr(claude_reading, "BACKGROUND_CLEANUP", 5)
    session = driver.ClaudeCodeAgent(CONFIG).new()
    if why:
        with pytest.raises(Unrecoverable, match=why):
            session(prompt)
    else:
        assert session(prompt) == "stopped"
    assert claude.said() == ["version", prompt, "stop a"] + (
        ["stop b"] if prompt == "timeout" else []
    )


def _turn_with(claude: Standins) -> tuple[driver.ClaudeCodeSession, Background]:
    """A session with a turn's work open, as its reader has it, and no process."""
    session = driver.ClaudeCodeAgent(CONFIG).new()
    work = Background({})
    session._background = work  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    session._ours = True  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    return session, work


@pytest.mark.parametrize(
    ("outstanding", "overdue"),
    [(False, False), (True, False), (False, True)],
    ids=["answer", "work-left", "answer-after-the-deadline"],
)
def test_a_result_settles_the_turn_only_where_it_leaves_nothing_outstanding_in_time(
    claude: Standins, outstanding: bool, overdue: bool
) -> None:
    session, work = _turn_with(claude)
    work.overdue = overdue
    if outstanding:
        work._live["run"] = "a"  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    line = json.dumps({"type": "result", "subtype": "success", "result": "hi"})

    list(session._read(line))  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    assert work.settled is not (outstanding or overdue)
    if work.timer is not None:
        work.timer.cancel()


@pytest.mark.parametrize(
    ("answer_in", "outstanding", "overdue", "fails"),
    [
        (False, False, False, False),
        (False, False, True, True),
        (False, True, False, True),
        (True, True, False, True),
        (True, False, False, False),
        (True, False, True, False),
    ],
    ids=[
        "nothing-yet",
        "overdue",
        "owed",
        "answer-in-work-started-since",
        "answer-in",
        "answer-in-and-a-lapse-after",
    ],
)
def test_a_turn_fails_for_what_is_owed_or_a_deadline_only_until_its_answer_is_in(
    claude: Standins, answer_in: bool, outstanding: bool, overdue: bool, fails: bool
) -> None:
    _, work = _turn_with(claude)
    work.answer_in = answer_in
    work.overdue = overdue
    if outstanding:
        work._live["run"] = "a"  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    assert work.unfinished is fails


@pytest.mark.parametrize(
    "outstanding", [False, True], ids=["overdue", "overdue-work-left"]
)
def test_an_attempt_ending_cuts_a_process_a_stop_request_is_held_up_on(
    claude: Standins, monkeypatch: pytest.MonkeyPatch, outstanding: bool
) -> None:
    monkeypatch.setattr(claude_reading, "BACKGROUND_CLEANUP", 0.05)
    session = driver.ClaudeCodeAgent(CONFIG).new()
    cut = threading.Event()
    work = Background({})
    # The wait timer's thread, writing a stop request to a process that does not read: it goes
    # on until the process is cut, and the cleanup that would cut it is cancelled with the
    # attempt.
    writing = threading.Event()

    def held() -> None:
        writing.set()
        cut.wait()

    work.timer = threading.Timer(0, held)
    work.timer.daemon = True
    work.timer.start()
    assert writing.wait(10)
    work.cleanup = threading.Timer(60, cut.set)
    work.overdue = True
    if outstanding:
        work._live["run"] = "a"  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    session._background = work  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(session, "_cuts", cut.set)
    # Shutting takes the lock that write is held under: it comes after the cut, or never.
    monkeypatch.setattr(
        session, "_shut", lambda: cut.is_set() or pytest.fail("shut first")
    )

    def nothing(self: object, prompt: str, schema: object = None) -> Iterator[object]:
        return iter(())

    monkeypatch.setattr(StreamSessionBase, "_stream", nothing)

    with pytest.raises(Unrecoverable):
        list(session._attempt("go", None))  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    assert cut.is_set()
    assert not work.timer.is_alive()


def test_a_stop_hook_does_not_restart_the_wait(
    claude: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 0.15)
    agent = driver.ClaudeCodeAgent(CONFIG)

    def again(occasion: Occasion) -> Verdict | None:
        if occasion.again:
            return None
        # The turn's deadline has already fired. A fresh wait would hang.
        monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 60)
        return Verdict(refused=True, because="grace")

    agent.hooks.on(Moment.STOP, again)
    assert agent.new()("grace") == "stopped"
    assert claude.said() == ["version", "grace", "stop a", "grace", "stop a"]


def test_a_stand_in_keeps_the_turns_deadline(
    claude: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 0.15)
    nous.then("claude/claude-gone", ["claude/claude-stand-in"])
    agent = driver.ClaudeCodeAgent(
        driver.ClaudeCodeAgentConfig(model="claude-gone", effort="high")
    )

    def again(occasion: Occasion) -> Verdict | None:
        if occasion.again:
            return None
        monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 60)
        return Verdict(refused=True, because="grace")

    agent.hooks.on(Moment.STOP, again)
    assert agent.new()("grace") == "stopped"
    assert claude.said().count("stop a") == 2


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


def test_a_child_still_writing_as_its_turn_fails_is_charged_once_at_its_model(
    claude: Standins,
) -> None:
    session = driver.ClaudeCodeAgent(CONFIG).new()
    told: list[Mapping[str, Usage]] = []
    session.bills(lambda _: lambda charged, _counting, _billing: told.append(charged))

    with pytest.raises(Unrecoverable, match="failed turn"):
        session("failure-child")

    # The child's request, left out of the failure's totals and in those written down: whole,
    # at its own model, from its report on -- never netted against the parent's answers.
    dear = {
        (one.input, one.output) for each in told if (one := each.get("claude-dear"))
    }
    assert dear == {(10, 4)}
    assert {model: (one.input, one.output) for model, one in told[-1].items()} == {
        "claude-stand-in": (0, 6),
        "claude-dear": (10, 4),
    }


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
    monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 0.5)
    # The stand-in confirms the stop of a, and never of b, within this: room for a on a loaded
    # host, where the round trip took longer than the half second the fixture gives.
    monkeypatch.setattr(claude_reading, "BACKGROUND_CLEANUP", 5)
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


@flow(agents=Workers, envs=EnvCollection, params=FlowParams)
async def sent_on(
    task: str,
    *,
    agents: Workers,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> None:
    async def again(stop: StopHookParams) -> StopHookResult:
        if stop.again:
            return StopHookResult()
        # The turn's deadline has already fired: a fresh wait would outlast the flow's.
        claude_reading.BACKGROUND_WAIT = 60
        return StopHookResult(block=True, reason="grace")

    agents.worker.on_stop(again)
    session = await agents.worker.spawn()
    ran = agents.worker.run(task, session=session)
    # A wait started again would last the 60 s the hook gives it: anything under that tells
    # it apart, and a loaded runner's turn takes a good many seconds.
    assert await asyncio.wait_for(ran, timeout=30) == "stopped"


async def test_a_flow_stop_hook_does_not_restart_the_wait(
    claude: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(claude_reading, "BACKGROUND_WAIT", 0.15)
    spec = AgentSpec("worker", HarnessKind.CLAUDE, "", "claude-haiku-4-5", "", "claude")
    await run_flow(
        sent_on,
        "grace",
        agents={"worker": open_agent(spec)},
        envs={},
        params={},
        budget=FlowBudget(cost=1),
    )
    assert claude.said() == ["version", "grace", "stop a", "grace", "stop a"]
