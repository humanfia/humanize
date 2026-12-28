"""What a flow worker does with what is still under way as a call's time is up or a run ends."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest

from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    package,
    seeded,
    started,
    usage,
    waited,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import Any

#: A flow whose body each test writes, and one beside it that is under way until it is cancelled.
ROLES = """
from datetime import timedelta
class Agents(AgentCollection):
    coder: Agent
    person: Outworlder
NONE = {"agents": {}, "envs": {}, "params": {}}
KEPT = []
def keeps(coro):
    KEPT.append(asyncio.create_task(coro))
    return KEPT[-1]
@flow
async def lingers(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
    await asyncio.sleep(3600)
@flow
async def stubborn(task, *, agents: Agents, envs: EnvCollection, params: FlowParams, ctx):
    try:
        await asyncio.sleep(3600)
    except asyncio.CancelledError:
        print("caught", flush=True)
    who = agents[task]
    print(await who.run("review", session=await who.spawn()))
@flow(resumable=True)
async def main(task, *, agents: Agents, envs: EnvCollection, params: FlowParams, ctx):
    coder, person = agents["coder"], agents["person"]
"""
GIVEN = {"agents": {"coder": "a0"}}


def flow(at: Path, body: str, *rest: str) -> Path:
    lines = body.strip("\n").splitlines()
    return package(
        at / "demo",
        ROLES + "\n".join(f"    {one}" for one in lines) + "\n" + "\n".join(rest),
        main="__init__:main",
        lingers="__init__:lingers",
        stubborn="__init__:stubborn",
        inner="__init__:main",
    )


# ------------------------------------------------------------------- a deadline and a turn


@pytest.mark.parametrize("nested", [False, True])
def test_a_turn_that_ends_as_its_time_is_up_hands_over_its_answer(
    tmp_path: Path, *, nested: bool
) -> None:
    """REQ-FLOW-029: 100 calls, each told its time is up around the answer of its last turn."""
    seed, dice = seeded()
    at = package(
        tmp_path / "demo",
        """
class Agents(AgentCollection):
    coder: Agent
@flow
async def main(task, *, agents: Agents, envs: EnvCollection, params: FlowParams):
    given = {"agents": agents, "envs": {}, "params": {}}
    async def one(at):
        try:
            return await load(":outer")(f"{at} {task}", **given)
        except DurationExceeded:
            return f"lost {at}"
    said = []
    for at in range(0, 100, 10):
        said += await asyncio.gather(*(one(each) for each in range(at, at + 10)))
    return said
@flow
async def outer(task, *, agents: Agents, envs: EnvCollection, params: FlowParams):
    given = {"agents": agents, "envs": {}, "params": {}}
    return await load(":inner")(task, **given)
@flow
async def inner(task, *, agents: Agents, envs: EnvCollection, params: FlowParams):
    coder = agents["coder"]
    return await coder.run(task.split()[0], session=await coder.spawn())
""",
        main="__init__:main",
        outer="__init__:outer",
        inner="__init__:inner",
    )
    late = [dice.choice((0, 0, 0.001, 0.005)) for _ in range(100)]
    calls: dict[str, str] = {}

    def begins(ask: Ask) -> Any:
        said = daemon.model.answers(ask)
        if "digest" in ask.params:
            name = ask.params["flow"]["ref"].rpartition(":")[2]
            if name == ("outer" if nested else "inner"):
                calls[ask.params["task"].split()[0]] = said["call"]
        return said

    def turns(ask: Ask) -> Any:
        # Said before the answer, as a daemon that ends the turn first may.
        at_ = ask.params["prompt"]
        daemon.tells("call.expire", call=calls[at_], message="time is up")
        waited(lambda: daemon.taken)
        time.sleep(late[int(at_)])
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["call.begin"] = begins
        daemon.on["agent.run"] = turns
        said = started(daemon, at, agents={"coder": "a0"}).result()["value"]
        assert said == [f"said {at_}" for at_ in range(100)], seed


def test_a_turn_that_goes_on_past_its_time_is_given_up_soon(tmp_path: Path) -> None:
    """REQ-FLOW-029: and so is what the flow does after one that ended in time."""
    at = flow(
        tmp_path,
        """
if ctx.depth == 2:
    await coder.run(task, session=await coder.spawn())
    await asyncio.sleep(3600)
said = []
for one in ("on", "over"):
    try:
        await load(":inner")(one, agents={"coder": coder}, envs={}, params={})
    except DurationExceeded as error:
        said.append(str(error))
return said
""",
    )

    def turns(ask: Ask) -> Any:
        call = list(daemon.model.calls)[-1]
        daemon.tells("call.expire", call=call, message=ask.params["prompt"])
        return ask.held() if ask.params["prompt"] == "on" else daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        before = time.monotonic()
        assert started(daemon, at, **GIVEN).result() == {"value": ["on", "over"]}
        assert time.monotonic() - before < 10


#: What a flow does whose turn is under way as its time is up, asked for in each way there is.
CUT = """
async def turn():
    try:
        return await who.run("on", session=await who.spawn())
    except Exception as error:
        print("caught", type(error).__name__)
        return "so far"
async def group():
    async with asyncio.TaskGroup() as tasks:
        both = [tasks.create_task(turn()) for _ in range(2)]
    return [one.result() for one in both]
who = {"person": person}.get(task.split()[0], coder)
if ctx.depth == task.count("nested") + 1:
    ways = {"group": group, "gather": lambda: asyncio.gather(turn(), turn())}
    try:
        return await ways.get(task.split()[1], turn)()
    except asyncio.CancelledError:
        # A second cancel would cut this short.
        await asyncio.sleep(0.8)
        print("cancelled")
        raise
given = {"agents": {"coder": coder, "person": person}, "envs": {}, "params": {}}
try:
    hard = Budget(duration=timedelta(minutes=1), graceful=False)
    return await load(":inner")(task, **given, budget=hard)
except DurationExceeded as error:
    return str(error)
"""
#: A flow that takes two turns, and catches the refusal of the second.
TWICE = """
from datetime import timedelta
made = Outworlder.new()
async def answers(params): return OutworlderRunHookResult(output="said " + params.prompt)
made.on_outworlder_run(answers)
if ctx.depth == 1 and "nested" in task:
    return await load(":inner")(
        task, agents={"coder": coder, "person": person}, envs={}, params={},
        budget=Budget(duration=timedelta(milliseconds=1)),
    )
said = [await coder.run("one", session=await coder.spawn())]
who = {"coder": coder, "person": person, "made": made}[task.split()[0]]
session = await who.spawn()
try:
    await who.run("two", session=session)
except DurationExceeded as error:
    said.append(f"caught {error}")
return said
"""


def lasting(seconds: float, *, graceful: bool) -> Callable[[Ask], Any]:
    """Answers `call.status` with a budget of a duration, as that of the epic is."""
    graces = {"duration": graceful, "cost": True, "output_tokens": True}

    def status(ask: Ask) -> Any:
        del ask
        return {"budget": {"duration": seconds, "graceful": graces}, "usage": usage()}

    return status


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("told", ["before", "after"])
@pytest.mark.parametrize(
    "way", ["coder alone", "person alone", "coder group", "coder gather"]
)
def test_a_turn_cut_off_by_the_time_of_its_call_is_a_cancel(
    tmp_path: Path, way: str, *, told: str, nested: bool
) -> None:
    """REQ-FLOW-029: the flow is cancelled, and its caller sees `DurationExceeded`.

    The turn is answered on another connection than the deadline is told on.
    """
    at = flow(tmp_path, CUT)
    turns = 1 if way.endswith("alone") else 2

    def tells() -> None:
        call = list(daemon.model.calls)[-1] if nested else "epic"
        daemon.tells("call.expire", call=call, message="time is up")

    def cuts(ask: Ask) -> Any:
        waited(lambda: len(daemon.seen(ask.method)) == turns)
        if ask.params["session"] == daemon.seen(ask.method)[0]["session"]:
            if told == "before":
                tells()
                waited(lambda: daemon.taken)
                time.sleep(0.1)
            else:
                threading.Timer(0.1, tells).start()
        elif told == "before":
            time.sleep(0.15)
        raise Refused("DurationExceeded", "cut off")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = daemon.on["outworlder.run"] = cuts
        daemon.on["call.status"] = lasting(60, graceful=False)
        run = started(daemon, at, **GIVEN, task=f"{way} nested" if nested else way)
        if nested:
            assert run.result() == {"value": "time is up"}
        else:
            with pytest.raises(Failed) as failed:
                run.result()
            assert (failed.value.kind, failed.value.message) == (
                "DurationExceeded",
                "time is up",
            )
        assert worker.log == "cancelled\n"


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("who", ["coder", "person"])
@pytest.mark.parametrize(
    "kind",
    ["SessionError", "ModelUnavailable", "OutputTokensExceeded", "DurationExceeded"],
)
def test_a_turn_that_failed_by_itself_as_its_time_is_up_says_why(
    tmp_path: Path, kind: str, who: str, *, nested: bool
) -> None:
    """REQ-FLOW-029: it ended in time, as one that is answered did, and says so first."""
    at = flow(tmp_path, CUT)

    def fails(ask: Ask) -> Any:
        call = list(daemon.model.calls)[-1] if nested else "epic"
        daemon.tells("call.expire", call=call, message="time is up")
        waited(lambda: daemon.taken)
        time.sleep(0.1)
        own = {"own": True} if kind.endswith("Exceeded") else {}
        raise Refused(kind, "it fell over", **own)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = daemon.on["outworlder.run"] = fails
        task = f"{who} alone nested" if nested else f"{who} alone"
        run = started(daemon, at, **GIVEN, task=task)
        assert run.result() == {"value": "so far"}
        assert worker.log == f"caught {kind}\n"


def test_a_turn_out_of_its_own_time_is_the_flows_to_catch(tmp_path: Path) -> None:
    """REQ-FLOW-029: at once, as the call it is taken in has time left."""
    at = flow(tmp_path, CUT)

    def cuts(ask: Ask) -> Any:
        del ask
        raise Refused("DurationExceeded", "cut off", own=True)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = cuts
        run = started(daemon, at, **GIVEN, task="coder alone")
        assert run.result() == {"value": "so far"}
        assert worker.log == "caught DurationExceeded\n"


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("who", ["coder", "person", "made"])
@pytest.mark.parametrize("told", ["before it is asked", "before", "after"])
def test_a_turn_refused_after_a_graceful_deadline_says_so(
    tmp_path: Path, told: str, who: str, *, nested: bool
) -> None:
    """REQ-FLOW-029: the flow may catch it, and what it returns reaches its caller."""
    at = flow(tmp_path, TWICE)

    def tells() -> None:
        call = list(daemon.model.calls)[-1] if nested else "epic"
        daemon.tells("call.expire", call=call, message="time is up")

    def reads() -> None:
        tells()
        waited(lambda: daemon.taken)
        time.sleep(0.1)

    def turns(ask: Ask) -> Any:
        if ask.params.get("prompt") == "one":
            if told == "before it is asked":
                reads()
            return daemon.model.answers(ask)
        if told == "before":
            reads()
        elif told == "after":
            threading.Timer(0.05, tells).start()
        raise Refused("DurationExceeded", "its time is spent")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        for method in ("agent.run", "outworlder.run", "call.check"):
            daemon.on[method] = turns
        daemon.on["call.status"] = lasting(0.001, graceful=True)
        task = f"{who} nested" if nested else who
        run = started(daemon, at, **GIVEN, task=task)
        assert run.result() == {"value": ["said one", "caught its time is spent"]}


def test_a_flow_that_goes_on_after_a_graceful_deadline_is_cancelled(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-029: it may catch a refusal, and yet has no more time."""
    at = flow(
        tmp_path,
        """
await coder.run("one", session=await coder.spawn())
try:
    await coder.run("two", session=await coder.spawn())
except DurationExceeded:
    print("caught")
await asyncio.sleep(3600)
""",
    )

    def turns(ask: Ask) -> Any:
        if ask.params["prompt"] == "one":
            daemon.tells("call.expire", call="epic", message="time is up")
            return daemon.model.answers(ask)
        raise Refused("DurationExceeded", "its time is spent")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = turns
        daemon.on["call.status"] = lasting(0.001, graceful=True)
        with pytest.raises(Failed) as failed:
            started(daemon, at, **GIVEN).result()
        assert failed.value.message == "time is up"
        assert worker.log == "caught\n"


def test_an_outworlder_the_flow_made_is_refused_by_the_cancel_too(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-029: while the answer of another turn is still waited for."""
    at = flow(
        tmp_path,
        """
made = Outworlder.new()
async def late():
    await asyncio.sleep(0.25)
    return await made.run("on", session=await made.spawn())
try:
    session = await coder.spawn()
    return await asyncio.gather(coder.run("on", session=session), late())
except BudgetExceeded:
    return "so far"
""",
    )

    def cuts(ask: Ask) -> Any:
        daemon.tells("call.expire", call="epic", message="time is up")
        return ask.held()

    def refuses(ask: Ask) -> Any:
        del ask
        raise Refused("DurationExceeded", "cut off")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = cuts
        daemon.on["call.check"] = refuses
        daemon.on["call.status"] = lasting(60, graceful=False)
        with pytest.raises(Failed) as failed:
            started(daemon, at, **GIVEN).result()
        assert failed.value.message == "time is up"
        assert daemon.seen("call.check")


@pytest.mark.parametrize("since", ["the cancel", "another turn", "a graceful one"])
def test_a_turn_asked_for_when_time_is_up_is_refused_at_once(
    tmp_path: Path, since: str
) -> None:
    """REQ-FLOW-029: no deadline is still to be told, or none before another turn ends."""
    at = flow(
        tmp_path,
        """
if task == "a graceful one" and ctx.depth == 1:
    given = {"agents": {"coder": coder}, "envs": {}, "params": {}}
    budget = Budget(duration=timedelta(milliseconds=1))
    return await load(":inner")(task, **given, budget=budget)
if task == "the cancel":
    ctx.state["ready"] = True
    try:
        await asyncio.sleep(3600)
    except asyncio.CancelledError:
        pass
else:
    keeps(coder.run("long", session=await coder.spawn()))
    await asyncio.sleep(0.2)
loop, refused = asyncio.get_running_loop(), 0
session, before = await coder.spawn(), loop.time()
for _ in range(10):
    try:
        await coder.run("more", session=session)
    except DurationExceeded:
        refused += 1
return [refused, loop.time() - before]
""",
    )

    def turns(ask: Ask) -> Any:
        if ask.params["prompt"] == "long":
            return ask.held()
        raise Refused("DurationExceeded", "its budget is spent")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        if since == "a graceful one":
            daemon.on["call.status"] = lasting(3600, graceful=False)
        run = started(daemon, at, **GIVEN, task=since)
        if since == "the cancel":
            daemon.until("state.set")
            daemon.tells("call.expire", call="epic", message="time is up")
        refused, took = run.result()["value"]
        assert refused == 10
        assert took < 5


# ------------------------------------------------------------------ what the end finds going


def test_a_stop_as_the_run_ends_does_not_cut_its_tasks_way_out_short(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032, REQ-FLOW-017."""
    at = flow(
        tmp_path,
        """
async def left():
    try:
        await load(":lingers")("held", **NONE)
    finally:
        ctx.state["settling"] = True
        await asyncio.sleep(0.3)
        ctx.state["accepted"] = True
keeps(left())
await asyncio.sleep(0.1)
return "done"
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, **GIVEN)
        daemon.until("state.set")
        for _ in range(2):
            daemon.tells("rpc.cancel", id=run.id)
        with pytest.raises(Failed) as failed:
            run.result()
        assert failed.value.kind == "Cancelled"
        assert daemon.kept[None] == {"settling": "true", "accepted": "true"}
        assert daemon.order("state.set", "worker.done")[-1] == "worker.done"


@pytest.mark.parametrize("who", ["coder", "person"])
def test_a_turn_under_way_in_a_task_answers_nothing_once_the_run_ends(
    tmp_path: Path, who: str
) -> None:
    """REQ-FLOW-032."""
    at = flow(
        tmp_path,
        f"""
async def review():
    said = await {who}.run("review", session=await {who}.spawn())
    print(said)
    ctx.state["verdict"] = said
keeps(load(":lingers")("held", **NONE))
keeps(review())
while "asked" not in ctx.state:
    ctx.state["asked"] = True
    await asyncio.sleep(0.2)
""",
    )
    turn = "agent.run" if who == "coder" else "outworlder.run"
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on[turn] = Ask.held
        assert started(daemon, at, **GIVEN).result() == {"value": None}
        assert len(daemon.seen(turn)) == 1
        assert daemon.kept[None] == {"asked": "true"}
        assert worker.log == ""


@pytest.mark.parametrize("who", ["coder", "person"])
def test_a_turn_taken_after_a_cancel_was_caught_is_given_up_as_the_run_ends(
    tmp_path: Path, who: str
) -> None:
    """REQ-FLOW-032: though its task was cancelled before, and is not cancelled again."""
    at = flow(
        tmp_path,
        f"""
given = {{"agents": {{"coder": coder, "person": person}}, "envs": {{}}, "params": {{}}}}
left = keeps(load(":stubborn")("{who}", **given))
await asyncio.sleep(0.2)
left.cancel()
await asyncio.sleep(0.3)
""",
    )
    turn = "agent.run" if who == "coder" else "outworlder.run"
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on[turn] = Ask.held
        before = time.monotonic()
        started(daemon, at, **GIVEN).result()
        assert time.monotonic() - before < 10
        (asked,) = [one for one in daemon.asks if one.method == turn]
        assert {"id": asked.id} in daemon.seen("rpc.cancel")
        assert worker.log == "caught\n"


def test_a_hook_asked_after_a_cancel_was_caught_is_cut_as_the_run_ends(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032: that of an outworlder the flow made, which no daemon is asked for."""
    at = flow(
        tmp_path,
        """
async def answer(params):
    try:
        await asyncio.sleep(3600)
    except asyncio.CancelledError:
        print("cut", flush=True)
        raise
made = Outworlder.new()
made.on_outworlder_run(answer)
given = {"agents": {"coder": coder, "person": made}, "envs": {}, "params": {}}
left = keeps(load(":stubborn")("person", **given))
await asyncio.sleep(0.2)
left.cancel()
await asyncio.sleep(0.3)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        before = time.monotonic()
        started(daemon, at, **GIVEN).result()
        assert time.monotonic() - before < 10
        assert worker.log == "caught\ncut\n"


def test_a_task_on_its_way_out_already_is_not_cancelled_again(tmp_path: Path) -> None:
    """REQ-FLOW-032: nor one that comes to be while the others end."""
    at = flow(
        tmp_path,
        """
async def left(name):
    try:
        await asyncio.sleep(3600)
    finally:
        try:
            if name == "first":
                keeps(left("second"))
            await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            print("cut short")
            raise
        ctx.state[name] = True
one = keeps(left("first"))
await asyncio.sleep(0)
one.cancel()
await asyncio.sleep(0)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, **GIVEN).result()
        assert daemon.kept[None] == {"first": "true", "second": "true"}
        assert worker.log == ""


@pytest.mark.parametrize("caught", [False, True])
def test_a_hook_that_leaves_with_a_status_fails_the_question(
    tmp_path: Path, *, caught: bool
) -> None:
    """REQ-FLOW-017: as the flow's own code would, and not the process."""
    at = flow(
        tmp_path,
        """
async def answer(params): raise SystemExit("no answer")
made = Outworlder.new()
made.on_outworlder_run(answer)
try:
    await made.run("ask", session=await made.spawn())
except SystemExit as error:
    if task == "caught":
        return str(error)
    raise
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, **GIVEN, task="caught" if caught else "left")
        if caught:
            assert run.result() == {"value": "no answer"}
            return
        with pytest.raises(Failed) as failed:
            run.result()
        assert (failed.value.kind, failed.value.data["type"]) == (
            "Raised",
            "SystemExit",
        )


def test_a_task_waiting_on_a_repository_flow_ends_with_the_run(tmp_path: Path) -> None:
    """REQ-FLOW-032, REQ-FLOW-017."""
    at = flow(
        tmp_path,
        """
async def calls():
    try:
        await load("git+file:///far@main")("far", **NONE)
    finally:
        ctx.state["wound"] = "up"
keeps(calls())
await asyncio.sleep(0.3)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["flow.resolve"] = Ask.held
        assert started(daemon, at, **GIVEN).result() == {"value": None}
        assert len(daemon.seen("flow.resolve")) == 1
        assert daemon.kept[None] == {"wound": '"up"'}


def test_a_hook_on_the_end_of_a_session_is_let_finish_as_the_run_ends(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032, REQ-FLOW-025: it is none of what the flow left running."""
    at = flow(
        tmp_path,
        """
async def ending(params):
    ctx.state["asked"] = True
    try:
        await asyncio.sleep(0.5)
    except asyncio.CancelledError:
        print("cut short")
        raise
    print("closed", flush=True)
    return SessionEndHookResult()
coder.on_session_end(ending)
await coder.run("warm", session=await coder.spawn())
keeps(load(":lingers")("held", **NONE))
await asyncio.sleep(0.3)
""",
    )
    ending: list[Any] = []

    def closes(ask: Ask) -> Any:
        moment: dict[str, Any] = {"hook": "session_end"}
        session = ask.params["session"]
        ending.append(daemon.call("hook.fire", session=session, moment=moment))
        ending[0].result()

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["session.close"] = closes
        run = started(daemon, at, **GIVEN)
        assert run.result() == {"value": None}
        assert ending[0].result() == {"hook": "session_end"}
        assert worker.log == "closed\n"


def test_an_outworlder_the_flow_made_answers_nothing_once_the_run_ends(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032."""
    at = flow(
        tmp_path,
        """
asked = asyncio.Event()
async def answer(params):
    asked.set()
    await asyncio.sleep(3600)
    return OutworlderRunHookResult(output="accepted")
made = Outworlder.new()
made.on_outworlder_run(answer)
async def review():
    try:
        ctx.state["verdict"] = await made.run("review", session=await made.spawn())
    except BaseException as error:
        print(type(error).__name__)
        raise
keeps(load(":lingers")("held", **NONE))
keeps(review())
await asked.wait()
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        assert started(daemon, at, **GIVEN).result() == {"value": None}
        assert daemon.kept.get(None, {}) == {}
        assert worker.log == "CancelledError\n"


def test_a_hook_cancelled_with_its_asker_ends_its_way_out_as_the_run_ends(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032."""
    at = flow(
        tmp_path,
        """
entered, cleaning = asyncio.Event(), asyncio.Event()
made = Outworlder.new()
async def answer(params):
    try:
        entered.set()
        await asyncio.sleep(3600)
    finally:
        cleaning.set()
        try:
            await asyncio.sleep(0.3)
        except asyncio.CancelledError:
            print("cut short")
            raise
        params.ctx.state["accepted"] = True
made.on_outworlder_run(answer)
asker = keeps(made.run("ask", session=await made.spawn()))
await entered.wait()
asker.cancel()
await cleaning.wait()
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, **GIVEN).result()
        assert daemon.kept[None] == {"accepted": "true"}
        assert worker.log == ""


# --------------------------------------------------------------------- the end of the process


def test_what_a_worker_imported_itself_is_left_out_of_every_collection(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-016: so that its end does not wait for all of it to be gone through."""
    at = flow(tmp_path, "import gc\nreturn gc.get_freeze_count() > 0")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at, **GIVEN).result() == {"value": True}


def test_what_a_flow_leaves_behind_is_still_let_go_of_as_its_worker_ends(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-016: as at the end of any other Python program."""
    at = flow(
        tmp_path,
        """
LEFT.append(open(Path(task, "unflushed"), "w"))
LEFT[0].write("gone")
Agent.unflushed = open(Path(task, "unflushed on a class of hmz.flows"), "w")
Agent.unflushed.write("gone")
Agent.kept = Tells(task, "class of hmz.flows")
one = Tells(task, "cycle")
one.itself = one
Held.kept = Tells(task, "class")
atexit.register(Path(task, "atexit").write_text, "gone")
""",
        """
import atexit, os
from pathlib import Path
LEFT = []
class Tells:
    def __init__(self, *at):
        self.file = os.open(Path(*at), os.O_WRONLY | os.O_CREAT)
    # What it needs is its own, since the names of a module go before what they name.
    def __del__(self, write=os.write):
        write(self.file, b"gone")
class Held(FlowParams):
    pass
""",
    )
    left = tmp_path / "left"
    left.mkdir()

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, **GIVEN, task=str(left)).result()
        daemon.stop()
        assert worker.ends() == 0

    assert {one.name: one.read_text() for one in left.iterdir()} == dict.fromkeys(
        (
            "unflushed",
            "unflushed on a class of hmz.flows",
            "cycle",
            "class",
            "class of hmz.flows",
            "atexit",
        ),
        "gone",
    )
