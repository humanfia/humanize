"""What a turn spends, attempt by attempt and model by model, against stand-in CLIs.

A turn is charged what every attempt at it spent -- a try that failed as surely as the try of
the place it fell back to -- each model's tokens at that model's price, and what a CLI reported
both as a request landed and again at the end counted once.
"""

from __future__ import annotations

import json
import time
import types
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import nous, prices
from hmz.coganchor.agents import (
    AgentBase,
    AgentConfig,
    Event,
    Failed,
    StreamSessionBase,
    Usage,
)
from hmz.flows import (
    Agent,
    AgentCollection,
    Budget,
    EnvCollection,
    FlowContext,
    FlowParams,
    HarnessKind,
    flow,
)
from hmz.harnessdrivers.builtin.codex.agent import CodexAgent
from hmz.harnessdrivers.builtin.codex.config import CodexAgentConfig
from hmz.model.budget import Billing, Counting
from hmz.runtime.flowing import AgentSpec, open_agent, run_flow
from tests.support.doubles_agents import standins
from tests.support.homes import setting

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

    from hmz.coganchor.agents.metering import Charge

#: A Claude that spends on the model it was started at: at the one a turn starts at it writes
#: six output tokens and crashes; at the one the turn falls back to it writes four, reported
#: as its message lands and again in the result it ends on.
CLAUDE = r"""
note()
session = flags.get("--session-id") or flags.get("--resume") or "s-none"
model = flags["--model"]
out({"type": "system", "subtype": "init", "session_id": session, "model": model,
     "served_by_anthropic": True, "apiKeySource": "none"})
for line in sys.stdin:
    held = json.loads(line)
    if held.get("type") == "control_request":
        continue
    note(held["message"]["content"][0]["text"])
    spent = {"model-cheap": 6, "model-dear": 4}[model]
    out({"type": "assistant", "message": {"id": "m-" + model, "model": model,
         "content": [{"type": "text", "text": "working"}],
         "usage": {"output_tokens": spent}}})
    if model == "model-cheap":
        print("claude: something broke", file=sys.stderr, flush=True)
        sys.exit(3)
    out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
         "result": "done", "usage": {"output_tokens": spent},
         "modelUsage": {model: {"outputTokens": spent}}})
"""


def _priced(dollars: float) -> list[dict[str, object]]:
    """A price list's items for a model whose output tokens cost `dollars` apiece."""
    return [{"category": "output_tokens", "price": dollars * 1_000_000}]


#: The list the turn is priced against: a dollar a token at one model, three at the other.
PRICES = {
    "currency": "USD",
    "unit": "per 1M tokens",
    "versions": [
        {
            "date": "2026-01-01",
            "models": [
                {"id": "model-cheap", "name": "Cheap", "pricingItems": _priced(1)},
                {"id": "model-dear", "name": "Dear", "pricingItems": _priced(3)},
            ],
        }
    ],
}


class Workers(AgentCollection):
    worker: Agent


@flow(agents=Workers, envs=EnvCollection, params=FlowParams)
async def spending(
    task: str,
    *,
    agents: Workers,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> tuple[float, int]:
    """One turn, and what the call has spent once it is over."""
    session = await agents.worker.spawn()
    await agents.worker.run(task, session=session)
    return ctx.usage.cost, ctx.usage.output_tokens


async def test_a_turn_is_charged_every_attempt_at_the_model_that_served_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = standins(tmp_path, monkeypatch)
    claude.install("claude", CLAUDE)
    monkeypatch.chdir(tmp_path)
    listed = tmp_path / "prices.json"
    listed.write_text(json.dumps(PRICES), encoding="utf-8")
    setting("prices", value=str(listed))
    # Past any refresh this process tried in the last hour, which would hold this one off.
    later = 10 * prices.STALE
    monkeypatch.setattr(
        prices,
        "time",
        types.SimpleNamespace(
            time=time.time, monotonic=lambda: later + time.monotonic()
        ),
    )
    assert prices.refresh(wait=True)
    nous.then("claude/model-cheap", ["claude/model-dear"])
    spec = AgentSpec("worker", HarnessKind.CLAUDE, "", "model-cheap", "", "claude")

    spent = await run_flow(
        spending,
        "go",
        agents={"worker": open_agent(spec)},
        envs={},
        params={},
        budget=Budget(cost=100),
    )

    # Six tokens at a dollar on the try that failed, and four at three dollars on the try that
    # answered -- the only split of ten tokens that comes to $18 at these prices.
    assert spent == (18.0, 10)
    launched = [one.flag("--model") for one in claude.calls() if not one.stdin]
    assert launched == ["model-cheap", "model-dear"]


#: A Codex app server whose first turn says what it spent again once it has completed, again
#: while a compaction runs, and again while the next turn runs, each time a running total past
#: the last; and whose compaction fails, and says what it spent late too.
CODEX = r"""
note()
turns = 0
said = 0


def notify(method, **params):
    out({"method": method, "params": params})


def total(turn, output, last=None):
    global said
    said = output
    notify("thread/tokenUsage/updated", threadId="thread", turnId=turn,
           tokenUsage={"last": last or {"outputTokens": 1},
                       "total": {"outputTokens": output}})


for line in sys.stdin:
    call = json.loads(line)
    if "id" not in call:
        continue
    method = call["method"]
    result = {}
    if method == "thread/start":
        result = {"thread": {"id": "thread"}}
    if method == "turn/start":
        turns += 1
        result = {"turn": {"id": "t%d" % turns}}
    out({"id": call["id"], "result": result})
    if method == "thread/compact/start":
        total("t1", said + 2)
        notify("turn/started", threadId="thread", turn={"id": "c1"})
        notify("item/completed", threadId="thread", turnId="c1",
               item={"id": "c", "type": "contextCompaction"})
        total("c1", said + 3)
        notify("turn/completed", threadId="thread",
               turn={"id": "c1", "status": "failed", "error": {"message": "no room"}})
        continue
    if method != "turn/start":
        continue
    turn = "t%d" % turns
    if turns == 2:
        total("t1", said + 2, {"inputTokens": 120, "outputTokens": 2})
        total("c1", said + 4)
    notify("item/completed", threadId="thread", turnId=turn,
           item={"id": "m" + turn, "type": "agentMessage", "text": "done " + turn})
    total(turn, said + (7 if turns == 1 else 3))
    notify("turn/completed", threadId="thread", turn={"id": turn, "status": "completed"})
    if turns == 1:
        total("t1", said + 3)
"""


@pytest.mark.timeout(30)
def test_what_codex_says_of_a_turn_late_is_charged_to_it_at_its_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("codex", CODEX)
    tiered: list[tuple[dict[str, float], str]] = []

    def tiers(request: Mapping[str, float], model: str) -> dict[str, float]:
        tiered.append((dict(request), model))
        return {}

    monkeypatch.setattr(prices, "tiered", tiers)
    agent = CodexAgent(CodexAgentConfig(model="gpt-a", effort=""))
    session = agent.new()
    charged: list[dict[str, float]] = []
    session.bills(_billed(charged))
    try:
        assert session("first") == "done t1"
        assert list(session.stream("/model gpt-b", native=True))[-1].kind == "result"
        with pytest.raises(Failed):
            list(session.stream("/compact", native=True))
        assert session("second") == "done t2"
        deadline = time.monotonic() + 5
        while sum(sum(one.values()) for one in charged) < 24:
            assert time.monotonic() < deadline, charged
            time.sleep(0.02)
    finally:
        agent.stop()

    # The first turn's attempt is charged all the first turn said, at its model, however late
    # and whoever was reading the thread then; the line moving the model nothing; the
    # compaction what it said, failed and late, at the model the thread last ran on -- which
    # is the one it ran on, the move taking hold at the next turn; the second turn its own.
    assert charged == [{"gpt-a": 14.0}, {}, {"gpt-a": 7.0}, {"gpt-b": 3.0}]
    # And a request said late is read against its own model's long-context line.
    assert ({"input": 120.0, "output": 2.0}, "gpt-a") in tiered


#: A Codex app server whose compaction, on a thread started for it, says what it spent as it
#: runs and again late, while the turn after it runs.
FRESH = r"""
note()
for line in sys.stdin:
    call = json.loads(line)
    if "id" not in call:
        continue
    method = call["method"]
    result = {"thread": {"id": "thread"}} if method == "thread/start" else {}
    if method == "turn/start":
        result = {"turn": {"id": "t1"}}
    out({"id": call["id"], "result": result})
    def total(turn, output):
        out({"method": "thread/tokenUsage/updated", "params": {
            "threadId": "thread", "turnId": turn,
            "tokenUsage": {"last": {"outputTokens": 1}, "total": {"outputTokens": output}}}})
    if method == "thread/compact/start":
        out({"method": "turn/started", "params": {"threadId": "thread", "turn": {"id": "c1"}}})
        total("c1", 2)
        out({"method": "turn/completed", "params": {
            "threadId": "thread", "turn": {"id": "c1", "status": "completed"}}})
    if method == "turn/start":
        total("c1", 5)
        out({"method": "item/completed", "params": {"threadId": "thread", "turnId": "t1",
             "item": {"id": "m", "type": "agentMessage", "text": "done"}}})
        total("t1", 6)
        out({"method": "turn/completed", "params": {
            "threadId": "thread", "turn": {"id": "t1", "status": "completed"}}})
"""


@pytest.mark.timeout(30)
def test_an_operation_is_charged_at_the_model_its_thread_runs_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("codex", FRESH)
    agent = CodexAgent(CodexAgentConfig(model="gpt-a", effort=""))
    session = agent.new()
    charged: list[dict[str, float]] = []
    session.bills(_billed(charged))
    try:
        assert list(session.stream("/rename work", native=True))[-1].kind == "result"
        assert list(session.stream("/model gpt-b", native=True))[-1].kind == "result"
        assert list(session.stream("/compact", native=True))[-1].kind == "result"
        assert session("go") == "done"
    finally:
        agent.stop()

    # The compaction ran on the model its thread was started on -- the move taking hold at
    # the next turn -- live and late alike.
    assert charged == [{}, {}, {"gpt-a": 5.0}, {"gpt-b": 1.0}]


def _billed(charged: list[dict[str, float]]) -> Callable[[object], Charge]:
    """A bill noting, attempt by attempt, the output tokens each model was last charged."""

    def opened(agent: object) -> Charge:
        del agent
        mine: dict[str, float] = {}
        charged.append(mine)

        def charge(
            told: Mapping[str, Usage], _counting: Counting, _billing: Billing
        ) -> None:
            mine.clear()
            mine.update(
                {model: one.output for model, one in told.items() if one.output}
            )

        return charge

    return opened


#: A Codex app server that says what a turn spent before it answers that turn's start, and
#: dies before it does: a start never answered, and what was spent meanwhile.
DYING = r"""
note()
for line in sys.stdin:
    call = json.loads(line)
    if "id" not in call:
        continue
    if call["method"] == "turn/start":
        out({"method": "thread/tokenUsage/updated",
             "params": {"threadId": "thread", "turnId": "t1",
                        "tokenUsage": {"last": {"outputTokens": 4},
                                       "total": {"outputTokens": 4}}}})
        sys.exit(1)
    started = call["method"] == "thread/start"
    out({"id": call["id"], "result": {"thread": {"id": "thread"}} if started else {}})
"""


@pytest.mark.timeout(30)
def test_what_codex_spends_on_a_start_it_never_answers_is_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("codex", DYING)
    agent = CodexAgent(CodexAgentConfig(model="gpt-a", effort=""))
    session = agent.new()
    charged: list[dict[str, float]] = []
    session.bills(_billed(charged))
    try:
        with pytest.raises(Failed):
            session("go")
    finally:
        agent.stop()

    assert charged[0] == {"gpt-a": 4.0}


#: A CLI held open over a stream, which fails every prompt and says only in that failure what
#: the attempt cost.
STREAMER = r"""
for line in sys.stdin:
    prompt = json.loads(line)["prompt"]
    note(prompt)
    if prompt != "answers":
        out({"kind": "failed", "text": "it could not", "spent": {"output": 5}})
        continue
    # One answer to the turn and one to each of two words put into it, each at one model.
    out({"kind": "text", "text": "working", "spent": {}})
    for _ in range(2):
        note(json.loads(sys.stdin.readline())["prompt"])
    for model, output in (("cheap", 5), ("dear", 4), ("cheap", 3)):
        out({"kind": "result", "text": "at " + model, "spent": {"output": output},
             "tokens": {model: output}})
"""


class _Streamed(StreamSessionBase):
    """A conversation with the `streamer` stand-in: a JSON line each way."""

    def _command(self) -> list[str]:
        return ["streamer"]

    def _write(self, text: str, ticket: str = "") -> str:
        return json.dumps({"prompt": text}) + "\n"

    def _read(self, line: str) -> Iterator[Event]:
        said = json.loads(line)
        yield Event(
            kind=said["kind"],
            text=said["text"],
            spent=Usage(said["spent"]),
            tokens=said.get("tokens", {}),
        )


class StreamerAgent(AgentBase):
    """The `streamer` stand-in's agent."""

    def new(self, cwd: str | os.PathLike[str] | None = None) -> _Streamed:
        return _Streamed(self, cwd)


def test_what_a_failed_attempt_says_it_spent_is_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("streamer", STREAMER)
    session = StreamerAgent(AgentConfig(model="model", effort="")).new()
    told: list[Mapping[str, Usage]] = []
    session.bills(lambda _: lambda charged, _counting, _billing: told.append(charged))

    with pytest.raises(Failed, match="it could not"):
        session("go")

    # Every attempt the turn made, each charged what its failure said it spent.
    tries = len(held.said("streamer"))
    assert tries >= 1
    charged = [{model: dict(usage) for model, usage in one.items()} for one in told]
    assert charged == [{"model": {"output": 5}}] * tries


#: A CLI held open over a stream that reports a request as it lands and then goes, as its
#: prompt says: having said nothing more, having said in a failure what the try cost, or
#: having said nothing at all.
LEAVING = r"""
for line in sys.stdin:
    prompt = json.loads(line)["prompt"]
    note(prompt)
    if prompt != "silent":
        out({"kind": "spends", "text": "", "spent": {"output": 5}})
    if prompt == "said":
        out({"kind": "failed", "text": "it could not", "spent": {"output": 5}})
        continue
    sys.exit(3)
"""


class _Leaving(_Streamed):
    """A conversation with the `leaving` stand-in, which reports each request as it lands."""

    def _command(self) -> list[str]:
        return ["leaving"]

    def _read(self, line: str) -> Iterator[Event]:
        if json.loads(line)["kind"] == "spends":
            self._spends(Usage(json.loads(line)["spent"]), model="model")
            return
        yield from super()._read(line)


class LeavingAgent(AgentBase):
    """The `leaving` stand-in's agent."""

    def new(self, cwd: str | os.PathLike[str] | None = None) -> _Leaving:
        return _Leaving(self, cwd)


@pytest.mark.parametrize(
    ("prompt", "exact"), [("gone", False), ("said", True), ("silent", True)]
)
def test_a_try_gone_before_it_said_what_it_spent_is_not_charged_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prompt: str, exact: bool
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("leaving", LEAVING)
    session = LeavingAgent(AgentConfig(model="model", effort="")).new()
    attempts: list[list[bool]] = []

    def opened(agent: object) -> Charge:
        del agent
        told: list[bool] = []
        attempts.append(told)
        return lambda _charged, counting, _billing: told.append(
            counting is Counting.EXACT
        )

    session.bills(opened)

    with pytest.raises(Failed):
        session(prompt)

    # A try gone once it had said some of what it spent, and before anything said all of it,
    # is not charged exactly; one that said its totals, or nothing at all, is.
    assert attempts
    assert all((told[-1] if told else True) is exact for told in attempts)


def test_every_answer_a_turn_is_given_is_charged_at_the_model_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("streamer", STREAMER)
    session = StreamerAgent(AgentConfig(model="model", effort="")).new()
    charged: list[dict[str, float]] = []
    session.bills(_billed(charged))

    turn = session.stream("answers")
    said = [next(turn)]
    session.interject("more")
    session.interject("again")
    said.extend(turn)

    assert said[-1].text == "at cheap"
    # The answers to the words put in as much as the one the turn ends on, each at its model.
    assert charged == [{"cheap": 8.0, "dear": 4.0}]
