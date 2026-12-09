"""pi, driven through `PiAgent` against a stand-in `pi --mode rpc` on PATH.

The stand-in holds one process for the whole session and takes its turns as JSON commands on
stdin: a `prompt` is answered with the events of one agent run -- a tool call arriving in
pieces, the thinking, the words -- and ends on `agent_settled`; a `steer` mid-run is a word put
into it; an `abort` stops it.
"""

from __future__ import annotations

import dataclasses
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from hmz.coganchor.agents import Failed, ReflectiveTool
from hmz.coganchor.gateway import gatewayable
from hmz.harnessdrivers.builtin.pi.agent import PiAgent, PiAgentConfig
from tests.integration.doubles_agents import (
    CHATTING,
    Endpoint,
    Standins,
    children,
    kinds,
    routing,
    serving,
    standins,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

CONFIG = PiAgentConfig(model="openai-codex/stand-in", effort="high")

#: The node pi would run on, found before a stand-in's PATH leaves only the system's own.
NODE = shutil.which("node")

PI = r"""
import queue, threading, time

note()
lines = queue.Queue()
held = []
SPENT = {"input": 10, "output": 5, "cacheRead": 2, "cacheWrite": 1}


def reading():
    for line in sys.stdin:
        lines.put(line)
    lines.put(None)


def take(waiting=None):
    if held:
        return held.pop(0)
    try:
        line = lines.get(timeout=waiting) if waiting else lines.get()
    except queue.Empty:
        return None
    return None if line is None else json.loads(line)


def part(event):
    out({"type": "message_update", "usage": SPENT, "assistantMessageEvent": event})


def steered(said):
    note("steer " + said)
    out({"type": "message_start", "message": {"role": "user",
         "content": [{"type": "text", "text": said}]}})


threading.Thread(target=reading, daemon=True).start()
while (told := take()) is not None:
    if told["type"] == "steer":
        steered(told["message"])
        continue
    if told["type"] in ("get_commands", "bash", "compact"):
        # Answered under the id it came with, as pi answers a command.
        data = {
            "get_commands": {"commands": [
                {"name": "fix-tests", "description": "Fix failing tests",
                 "source": "prompt"},
                {"name": "skill:review", "description": "Review", "source": "skill"},
            ]},
            "bash": {"output": "ran " + told.get("command", ""), "exitCode": 0},
            "compact": {"summary": "s", "tokensBefore": 1200, "usage": SPENT},
        }[told["type"]]
        if told["type"] != "get_commands":
            quiet = " quietly" if told.get("excludeFromContext") else ""
            note(told["type"] + " " + told.get("command", told.get(
                "customInstructions", "")) + quiet)
        out({"type": "response", "id": told.get("id"), "command": told["type"],
             "success": True, "data": data})
        continue
    if told["type"] != "prompt":
        note(told["type"])
        out({"type": "response", "command": told["type"], "success": True})
        continue
    said = told["message"]
    note(said)
    if said == "rejected":
        out({"type": "response", "command": "prompt", "success": False,
             "error": "pi would not take it"})
        sys.exit(1)
    if said == "crash":
        print("pi: something broke", file=sys.stderr, flush=True)
        sys.exit(3)
    out({"type": "response", "command": "prompt", "success": True})
    out({"type": "agent_start"})
    out({"type": "message_start", "message": {"role": "user",
         "content": [{"type": "text", "text": said}]}})
    part({"type": "thinking_end", "contentIndex": 0, "content": "thinking about " + said})
    part({"type": "toolcall_start", "contentIndex": 2, "id": "call_1", "toolName": "bash"})
    for piece in ('{"comm', 'and": "echo ', said + '"}'):
        part({"type": "toolcall_delta", "contentIndex": 2, "delta": piece})
    part({"type": "toolcall_end", "contentIndex": 2,
          "toolCall": {"type": "toolCall", "id": "call_1", "name": "bash",
                       "arguments": {"command": "echo " + said}}})
    if said == "slow":
        while (more := take()) is not None and more["type"] != "abort":
            held.append(more)
        note("abort")
        out({"type": "message_end", "message": {"role": "toolResult",
             "toolCallId": "call_1", "isError": True,
             "content": [{"type": "text", "text": "Operation aborted"}]}})
        out({"type": "agent_end"})
        out({"type": "agent_settled"})
        out({"type": "response", "command": "abort", "success": True})
        continue
    if said.startswith("use ") and "--extension" in flags:
        # A flow's callback, reached for through the extension pi was handed: loaded by node
        # as pi loads it, and the tool it registered called as pi calls one.
        import subprocess
        _, name, *given = said.split(" ", 2)
        said = subprocess.run(
            [os.environ["HMZ_TEST_NODE"], os.environ["HMZ_TEST_HARNESS"],
             flags["--extension"], name, *given],
            capture_output=True, text=True, timeout=60,
        ).stdout.strip()
    part({"type": "text_end", "contentIndex": 1, "content": said})
    errored = {"errorMessage": "it could not finish"} if said == "unfinished" else {}
    out({"type": "message_end", "message": {"role": "assistant",
         "content": [] if errored else [{"type": "text", "text": said}],
         "usage": SPENT, **errored}})
    out({"type": "agent_end"})
    if errored:
        out({"type": "agent_settled"})
        sys.exit(1)
    # A run told `start` goes on until a word is steered into it, which it takes before
    # settling: one run, however many things were said in it.
    if said == "start":
        while (more := take(30)) is not None and more["type"] != "steer":
            held.append(more)
        if more is not None:
            steered(more["message"])
    out({"type": "agent_settled"})
"""


@pytest.fixture
def pi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("pi", PI)
    return held


def test_a_turn_says_what_it_did_and_what_it_spent(pi: Standins) -> None:
    said = list(PiAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert said[1].text == "bash echo hello"
    assert said[-1].text == "hello"
    assert dict(said[-1].tokens) == {"openai-codex/stand-in": 18}


def test_one_process_holds_the_session_across_turns(pi: Standins) -> None:
    session = PiAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    launch, *_ = pi.calls()
    assert len({one.pid for one in pi.calls()}) == 1
    assert launch.argv[:2] == ["--mode", "rpc"]
    assert launch.flag("--model") == "openai-codex/stand-in"
    assert launch.flag("--thinking") == "high"
    assert launch.flag("--session-id") == session.id
    assert pi.said() == ["one", "two"]


def test_a_chats_native_input_is_served_by_pis_own_commands(pi: Standins) -> None:
    session = PiAgent(CONFIG).new()

    def native(typed: str) -> str:
        return list(session.stream(typed, native=True))[-1].text

    assert [one.name for one in session.natives()] == ["", "!", "compact"]
    assert session("one") == "one"
    assert [(one.sigil, one.name, one.how) for one in session.natives()] == [
        ("!", "", "call"),
        ("!", "!", "call"),
        ("/", "compact", "call"),
        ("/", "fix-tests", "pass"),
        ("/", "skill:review", "pass"),
    ]
    assert native("!ls -la") == "ran ls -la"
    assert native("!!ls") == "ran ls"
    assert native("/compact keep the tests") == "compacted from 1200 tokens"
    assert native("/fix-tests") == "/fix-tests"
    assert session("!ls") == "!ls"  # a flow's prompt is only ever text
    assert len({one.pid for one in pi.calls()}) == 1
    assert pi.said() == [
        "one",
        "bash ls -la",
        "bash ls quietly",
        "compact keep the tests",
        "/fix-tests",
        "!ls",
    ]


def test_a_word_put_in_mid_run_reaches_it(pi: Standins) -> None:
    session = PiAgent(CONFIG).new()
    said: list[str] = []

    for event in session.stream("start"):
        if event.kind == "reasoning":
            session.interject("actually, stop")
        said.append(event.kind)

    assert said.count("result") == 1
    assert "took" in said
    assert pi.said() == ["start", "steer actually, stop"]
    assert session("after") == "after"


def test_a_turn_cut_off_is_aborted_and_the_session_goes_on(pi: Standins) -> None:
    session = PiAgent(CONFIG).new()

    def cuts() -> None:
        for event in session.stream("slow"):
            if event.kind == "tool":
                threading.Thread(target=session.cut, kwargs={"why": "stopped"}).start()

    cutting = threading.Thread(target=cuts)
    cutting.start()
    cutting.join(30)

    assert not cutting.is_alive()
    assert pi.said() == ["slow", "abort"]
    assert session("after") == "after"


def test_a_refused_prompt_and_an_errored_message_are_failed_turns(
    pi: Standins,
) -> None:
    session = PiAgent(CONFIG).new()

    with pytest.raises(Failed, match="pi would not take it"):
        session("rejected")
    with pytest.raises(Failed, match="it could not finish"):
        PiAgent(CONFIG).new()("unfinished")


def test_a_pi_that_exits_mid_session_fails_the_turn(pi: Standins) -> None:
    with pytest.raises(Failed) as failed:
        PiAgent(CONFIG).new()("crash")

    assert "something broke" in str(failed.value.stderr)


@pytest.mark.parametrize(("writes", "withheld"), [(False, "edit,write"), (True, None)])
def test_a_fence_that_writes_nothing_is_given_no_tools_that_write_and_keeps_its_shell(
    pi: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    writes: bool,
    withheld: str | None,
) -> None:
    from hmz.coganchor.fence import Fence

    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: Fence) -> list[str]:
        del fence
        return argv

    # Held by nothing here: what is checked is what pi is told, not what the fence refuses.
    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    work = (tmp_path / "work").resolve()
    work.mkdir()
    drawn = Fence(read=("/",), write=(str(work),) if writes else ())
    config = dataclasses.replace(CONFIG, fence=drawn)

    PiAgent(config).new(work)("hello")

    assert pi.calls()[0].flag("--exclude-tools") == withheld


#: A `pi --mode rpc` that does what the real one does with `--provider`: finds that provider in
#: `models.json` under its home, the model `--model` names among its models and the key its
#: `apiKey` names in the environment, and asks the provider's `baseUrl` for every prompt.
ROUTED = (
    CHATTING
    + r"""
home = os.environ.get("PI_CODING_AGENT_DIR") or os.path.expanduser("~/.pi/agent")
with open(os.path.join(home, "models.json")) as declared:
    held = json.load(declared)["providers"][flags["--provider"]]
model = flags["--model"]
key = os.environ[held["apiKey"].removeprefix("$")]
note()
for line in sys.stdin:
    told = json.loads(line)
    if told["type"] != "prompt":
        out({"type": "response", "command": told["type"], "success": True})
        continue
    said = told["message"]
    note(said)
    body = (chatted(held["baseUrl"], key, model, said)
            if model in [one["id"] for one in held["models"]] else "no such model: " + model)
    out({"type": "response", "command": "prompt", "success": True})
    out({"type": "agent_start"})
    out({"type": "message_end", "message": {"role": "assistant",
         "content": [{"type": "text", "text": body}],
         "usage": {"input": 1, "output": 1, "cacheRead": 0, "cacheWrite": 0}}})
    out({"type": "agent_end"})
    out({"type": "agent_settled"})
"""
)


@pytest.fixture
def upstream() -> Iterator[Endpoint]:
    """The endpoint an account of litellm's is on, shut once the test is done with it."""
    yield from serving()


@pytest.mark.timeout(240)
@pytest.mark.skipif(not gatewayable(), reason="the [litellm] extra is not installed")
def test_a_turn_through_a_litellm_gateway_reaches_the_accounts_endpoint(
    upstream: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch, "OPENAI_API_KEY", "LITELLM_GATEWAY_KEY")
    held.install("pi", ROUTED)
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    routing(tmp_path, monkeypatch, "pi", upstream)
    # The model as litellm's catalogue spells one, with its provider in front.
    agent = PiAgent(PiAgentConfig(model="openai/stand-in", effort="", provider="gw"))
    try:
        said = agent.new(tmp_path)("say hi")
        through = agent.gateway
        assert through is not None
    finally:
        agent.stop()

    assert said == "say hi"
    assert [one["model"] for one in upstream.asked] == ["stand-in"]
    call = held.calls("pi")[0]
    assert call.env["OPENAI_API_KEY"] is None
    assert call.env["LITELLM_GATEWAY_KEY"] is None
    assert not through.running
    # And not started again by being taken out of pi's file.
    assert not any("litellm.proxy" in argv for _, argv in children())
    # Declared in a copy of pi's file in its virtual home, never in the user's own.
    assert not (tmp_path / "home/.pi/agent/models.json").exists()


#: What a stand-in pi runs to load the extension it was handed and call one tool of it: the
#: factory given an API with `registerTool` alone, and the tool's `execute` called as pi's is.
HARNESS = """
const [extension, name, given] = process.argv.slice(2);
const tools = new Map();
Promise.resolve(require(extension)({ registerTool: (tool) => tools.set(tool.name, tool) }))
  .then(() => tools.get(name).execute("call-1", JSON.parse(given || "{}")))
  .then(
    (result) => result.content.map((one) => one.text).join(""),
    (why) => `failed: ${why.message}`,
  )
  .then((said) => {
    console.log(said);
    process.exit(0);
  });
"""


@pytest.mark.skipif(NODE is None, reason="no node to load pi's extension with")
def test_a_callback_offered_is_run_here_when_the_model_reaches_for_it(
    pi: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = tmp_path / "harness.cjs"
    harness.write_text(HARNESS, encoding="utf-8")
    monkeypatch.setenv("HMZ_TEST_NODE", str(NODE))
    monkeypatch.setenv("HMZ_TEST_HARNESS", str(harness))

    class Asked(BaseModel):
        word: str

    heard: list[str] = []

    def shout(asked: Asked) -> str:
        heard.append(asked.word)
        return asked.word.upper()

    def refuse() -> str:
        raise ValueError("not today")

    session = PiAgent(CONFIG).new()
    session.offers(
        [
            ReflectiveTool("shout", "Says a word louder.", shout, Asked),
            ReflectiveTool("refuse", "Says no.", refuse),
        ]
    )

    assert session('use humanize_shout {"word": "hi"}') == "HI"
    assert session("use humanize_refuse") == "failed: ValueError: not today"
    assert heard == ["hi"]
    extension = Path(str(pi.calls()[0].flag("--extension")))
    assert extension.name == "tools.cjs"
    assert "pi_tools.cjs" in extension.read_text(encoding="utf-8")

    session.offers(None)

    assert session("after") == "after"
    assert pi.calls()[-1].flag("--extension") is None
