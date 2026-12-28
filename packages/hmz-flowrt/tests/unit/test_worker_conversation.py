"""How a flow worker converses with the daemon that started it, by `protocol/flow` alone."""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from typing import TYPE_CHECKING

import pytest

from tests.support.core.doubles_callback import (
    LONGEST,
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    package,
    seeded,
    started,
    value,
    waited,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

#: A flow with an agent, an environment and a person, whose body each test writes.
ROLES = """
class Coder(Agent, SteeringAgentMixin): ...
class Agents(AgentCollection):
    coder: Coder
    person: Outworlder
class Work(LocalEnv, ShellEnvMixin, FilesEnvMixin): ...
class Envs(EnvCollection):
    work: Work
@flow(resumable=True)
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder, person, work = agents["coder"], agents["person"], envs["work"]
"""


#: What a refusal raised from a throttled harness says.
HELD_UP = {"refused": "HarnessThrottled"}


def flow(at: Path, body: str, *rest: str, **entries: Any) -> Path:
    """A flow of these roles whose function does this."""
    lines = body.strip("\n").splitlines()
    return package(
        at / "demo",
        ROLES + "\n".join(f"    {one}" for one in lines) + "\n" + "\n".join(rest),
        **entries,
    )


# ------------------------------------------------------------------ taking work, and ending


def test_a_flow_has_the_environment_the_daemon_handed_it(tmp_path: Path) -> None:
    """REQ-FLOW-013: `PWD` as well, which says where the daemon was started and not the flow."""
    at = flow(tmp_path, "import os; return [os.environ['PWD'], os.getcwd()]")
    home = tmp_path / "home"
    handed = ["/", str(home.resolve())]
    assert value(at, home, agents={"coder": "a0"}) == handed


def test_what_the_daemon_calls_a_session_is_no_id_of_it(tmp_path: Path) -> None:
    """REQ-FLOW-013: a flow that asks for the one its harness gave it is not told another."""
    at = flow(tmp_path, "return hasattr(await coder.spawn(), 'id')")
    assert value(at, tmp_path / "home", agents={"coder": "a0"}) is False


def test_a_run_is_answered_once_and_the_worker_ends_as_it_is_told(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-012, REQ-FLOW-013, REQ-FLOW-015, REQ-FLOW-016."""
    at = flow(tmp_path, "return task")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": "the task"}
        assert worker.process.poll() is None
        daemon.stop()
        assert worker.ends() == 0
        waited(lambda: not daemon.connections)
        assert daemon.order("call.begin", "call.end", "worker.done") == [
            "call.begin",
            "call.end",
            "worker.done",
        ]


def test_a_worker_takes_the_command_line_of_a_flow_of_format_1(tmp_path: Path) -> None:
    """REQ-FLOW-013: `hmz-flowrt-worker --package .`, whose entries name no function."""
    at = package(
        tmp_path / "bare",
        "@flow\nasync def main(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):\n    return task\n",
        main=None,
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "h", "--package", str(at)):
        said = daemon.call("flow.describe", at=str(at), entry="main").result()
        assert said["ref"] == "bare:main"
        assert started(daemon, at).result() == {"value": "the task"}


def test_a_worker_nobody_started_says_so(tmp_path: Path) -> None:
    """REQ-FLOW-013."""
    with Daemon() as daemon:
        daemon.token = ""
        with Worker(daemon, tmp_path) as worker:
            assert worker.ends() == 2
            assert "HMZ_FLOW_CALLBACK" in worker.log


def test_a_worker_whose_daemon_is_gone_cancels_its_flow_and_fails(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-016."""
    at = flow(
        tmp_path,
        """
try:
    await coder.run("on", session=await coder.spawn())
finally:
    print("let go of")
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = Ask.held
        started(daemon, at, agents={"coder": "a0"})
        daemon.until("agent.run")
        daemon.close()
        assert worker.ends() not in (0, None)
        assert "let go of" in worker.log


@pytest.mark.parametrize("hangs", ["time.sleep(3600)", "while True: pass"])
def test_a_worker_stuck_in_an_import_ends_once_its_daemon_is_gone(
    tmp_path: Path, hangs: str
) -> None:
    """REQ-FLOW-016: though nothing else in it runs."""
    at = package(
        tmp_path / "demo", f"import time\nprint('importing', flush=True)\n{hangs}\n"
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.call("flow.describe", at=str(at), entry="main")
        waited(lambda: "importing" in worker.log)
        daemon.close()
        assert worker.ends(60) == 1


def test_a_flow_that_blocks_as_its_daemon_goes_still_tidies_up(tmp_path: Path) -> None:
    """REQ-FLOW-016."""
    at = flow(
        tmp_path,
        """
import time
try:
    await coder.run("on", session=await coder.spawn())
finally:
    time.sleep(6)
    print("tidied")
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = Ask.held
        started(daemon, at, agents={"coder": "a0"})
        daemon.until("agent.run")
        daemon.close()
        assert worker.ends() == 1
        assert "tidied" in worker.log


def test_a_flow_that_hears_late_of_its_daemon_has_all_its_time(tmp_path: Path) -> None:
    """REQ-FLOW-016: counted from when it is cancelled, and not from when the daemon went."""
    at = flow(
        tmp_path,
        """
import time
ctx.state["blocking"] = True
time.sleep(12)
try:
    await asyncio.sleep(3600)
finally:
    await asyncio.sleep(6)
    print("tidied")
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, agents={"coder": "a0"})
        daemon.until("state.set")
        time.sleep(0.2)
        daemon.close()
        assert worker.ends(60) == 1
        assert "tidied" in worker.log


def test_a_worker_refused_its_protocol_ends(tmp_path: Path) -> None:
    """REQ-FLOW-015."""

    def refuses(connection: socket.socket) -> None:
        lines = connection.makefile("rb")
        lines.readline()
        ask = json.loads(lines.readline())
        error = {"code": 426, "message": "2", "data": {"kind": "ProtocolMismatch"}}
        said = {"jsonrpc": "2.0", "id": ask["id"], "error": error}
        connection.sendall(json.dumps(said).encode() + b"\n")

    with Daemon() as daemon:
        daemon.serving = refuses
        with Worker(daemon, tmp_path) as worker:
            assert worker.ends() not in (0, None)


def test_what_a_flow_prints_is_its_log_and_a_line_left_open_is_printed_too(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-013: the conversation has a socket of its own."""
    at = flow(
        tmp_path,
        """
import sys
print("out\\udc80", end="")
print("err", file=sys.stderr)
import os; os.write(1, b'{"jsonrpc":"2.0"}\\n')
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        assert started(daemon, at, agents={"coder": "a0"}).result() == {"value": None}
        daemon.stop()
        assert worker.ends() == 0
        assert "out\\udc80" in worker.log
        assert "err\n" in worker.log


def test_what_is_written_straight_to_a_descriptor_is_not_printed(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-013: what Python prints is the standard output, and the rest the error."""
    at = flow(
        tmp_path,
        """
import logging, os, subprocess, sys
print("to out")
print("to err", file=sys.stderr)
logging.warning("a warning")
os.write(1, b"straight to 1\\n")
os.write(2, b"straight to 2\\n")
subprocess.run(["/bin/sh", "-c", "echo another to 1; echo another to 2 >&2"], check=True)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, agents={"coder": "a0"}).result()
        daemon.stop()
        assert worker.ends() == 0
        assert worker.printed == "to out\nto err\nWARNING:root:a warning\n"
        assert worker.raw.splitlines() == [
            "straight to 1",
            "straight to 2",
            "another to 1",
            "another to 2",
        ]


def test_a_thread_a_flow_leaves_does_not_keep_the_worker(tmp_path: Path) -> None:
    """REQ-FLOW-016."""
    at = flow(
        tmp_path,
        "import threading\nthreading.Thread(target=threading.Event().wait).start()",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, agents={"coder": "a0"}).result()
        daemon.stop()
        assert worker.ends(30) == 0


@pytest.mark.parametrize(
    "leaves",
    [
        "asyncio.get_running_loop().run_in_executor(None, threading.Event().wait)",
        "global KEPT; KEPT = asyncio.create_task(stubborn()); await asyncio.sleep(0)",
    ],
)
def test_what_a_flow_never_ends_keeps_neither_its_answer_nor_the_worker(
    tmp_path: Path, leaves: str
) -> None:
    """REQ-FLOW-032, REQ-FLOW-016: with the 30 s it is waited for cut to a third of one."""
    at = flow(
        tmp_path,
        f"""
import threading
from hmz.flows._internal import serving
assert serving._LEFT == 30
serving._LEFT = 0.3
async def stubborn():
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            try:
                await coder.spawn()
            except FlowCancelled:
                print("cancelled")
{leaves}
return "done"
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": "done"}
        daemon.stop()
        assert worker.ends(30) == 0
        assert ("cancelled" in worker.log) == ("stubborn" in leaves)


def test_a_task_that_caught_a_cancel_and_went_on_is_waited_for_and_left(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032: with the 30 s it is waited for cut to one."""
    at = flow(
        tmp_path,
        """
from hmz.flows._internal import serving
assert serving._LEFT == 30
serving._LEFT = 1.0
async def polls():
    for _ in range(2):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            print("caught", flush=True)
global KEPT
KEPT = asyncio.create_task(polls())
await asyncio.sleep(0)
KEPT.cancel()
await asyncio.sleep(0)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        before = time.monotonic()
        started(daemon, at, agents={"coder": "a0"}).result()
        assert 1 <= time.monotonic() - before < 20
        assert worker.log.count("caught") == 1
        assert "1 tasks of the flow did not end" in worker.log


# --------------------------------------------------------------------------- giving calls up


def test_a_flow_that_gives_up_a_turn_cancels_it(tmp_path: Path) -> None:
    """REQ-FLOW-017."""
    at = flow(
        tmp_path,
        """
turn = asyncio.create_task(coder.run("on", session=await coder.spawn()))
await asyncio.sleep(0.1)
turn.cancel()
try:
    await turn
except asyncio.CancelledError:
    return "given up"
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = Ask.held
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": "given up"}
        turn = next(one for one in daemon.asks if one.method == "agent.run")
        assert {"id": turn.id} in daemon.seen("rpc.cancel")


def test_an_epic_stopped_ends_its_calls_and_is_answered_cancelled(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-017."""
    at = flow(
        tmp_path,
        """
try:
    await load(":inner")("x", agents={"coder": coder}, envs={}, params={})
finally:
    ctx.state["out"] = True
""",
        "class One(AgentCollection):\n    coder: Agent",
        "@flow",
        "async def inner(task, *, agents: One, envs: EnvCollection, params: FlowParams):",
        "    await agents['coder'].run('on', session=await agents['coder'].spawn())",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = Ask.held
        run = started(daemon, at, agents={"coder": "a0"})
        daemon.until("agent.run")
        daemon.tells("rpc.cancel", id=run.id)
        with pytest.raises(Failed) as failed:
            run.result()
        assert (failed.value.code, failed.value.kind) == (-32800, "Cancelled")
        assert [one["ok"] for one in daemon.seen("call.end")] == [False, False]
        assert daemon.kept[None] == {"out": "true"}


@pytest.mark.parametrize("count", [1, 40])
def test_a_cancel_of_what_is_answered_or_was_never_asked_changes_nothing(
    tmp_path: Path, count: int
) -> None:
    """REQ-FLOW-017."""
    at = flow(tmp_path, "return task")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        for _ in range(count):
            said = daemon.call("flow.describe", at=str(at), entry="main")
            said.result()
            daemon.tells("rpc.cancel", id=said.id)
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": "the task"}


@pytest.mark.parametrize("first", ["call", "cancel"])
def test_a_call_given_up_before_it_begins_is_answered_and_does_nothing(
    tmp_path: Path, first: str
) -> None:
    """REQ-FLOW-017: both handed out by one `worker.take`, in either order."""
    at = flow(tmp_path, "print('ran')")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        started(daemon, at, agents={"coder": "a0"}).result()
        with daemon.lock:
            following = ""
            if first == "cancel":
                before = str(daemon.call("flow.describe", at=str(at), entry="main").id)
                following = f"d{int(before[1:]) + 1}"
                daemon.tells("rpc.cancel", id=following)
            given_up = started(daemon, at, agents={"coder": "a0"})
            if first == "call":
                daemon.tells("rpc.cancel", id=given_up.id)
            else:
                assert given_up.id == following
        with pytest.raises(Failed) as failed:
            given_up.result()
        assert (failed.value.code, failed.value.kind) == (-32800, "Cancelled")
        assert worker.log == "ran\n"


def test_an_answer_the_daemon_will_not_keep_is_answered_as_an_error(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-015, REQ-FLOW-018."""
    at = flow(tmp_path, "return 'x' * 100_000")

    def full(ask: Ask) -> Any:
        raise Refused("TooLarge", f"no room for {ask.params['size']} bytes")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["blob.create"] = full
        with pytest.raises(Failed, match="no room for 100002 bytes") as failed:
            started(daemon, at, agents={"coder": "a0"}).result()
        assert failed.value.kind == "InternalError"
        assert len(daemon.seen("worker.done")) == 1


def test_what_arrives_though_it_was_given_up_is_given_back(tmp_path: Path) -> None:
    """REQ-FLOW-017: a result that crosses the cancel."""
    at = package(
        tmp_path / "demo",
        """
class Box(Env, ShellEnvMixin, SubdirEnvMixin): ...
class Pools(EnvPoolCollection):
    boxes: EnvPool[Box]
class Agents(AgentCollection):
    coder: Agent
class Envs(EnvCollection):
    work: Box
async def gives_up(waiting):
    task = asyncio.ensure_future(waiting)
    await asyncio.sleep(0.2)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return True
    return False
@flow
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams, pools: Pools):
    sub = load(":inner")
    return [
        await gives_up(pools["boxes"].acquire()),
        await gives_up(envs["work"].derive_subdir(subdir="x")),
        await gives_up(agents["coder"].spawn()),
        await gives_up(sub("x", agents={}, envs={}, params={})),
    ]
@flow
async def inner(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
    print("inner ran")
""",
        main="__init__:main",
        inner="__init__:inner",
    )

    def crossing(ask: Ask) -> Any:
        if ask.method == "call.begin" and "digest" not in ask.params:
            return daemon.model.answers(ask)
        assert ask.cancelled.wait(30)
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        for one in ("pool.acquire", "env.derive", "session.open", "call.begin"):
            daemon.on[one] = crossing
        said = started(
            daemon,
            at,
            agents={"coder": "a0"},
            envs={"work": "e0"},
            pools={"boxes": "p0"},
        ).result()
        assert said == {"value": [True] * 4}
        assert len(daemon.seen("env.release")) == 2
        assert len(daemon.seen("session.close")) == 1
        inner = [one["call"] for one in daemon.seen("call.end") if not one["ok"]]
        assert len(inner) == 1
        assert "inner ran" not in worker.log


def test_cancels_in_any_order_leave_each_call_answered_once(tmp_path: Path) -> None:
    """REQ-FLOW-017, REQ-FLOW-014: 120 random runs of turns taken, given up and answered."""
    seed, dice = seeded()
    at = flow(
        tmp_path,
        """
import random
dice = random.Random(int(task))
async def one(at):
    session = await coder.spawn()
    turn = asyncio.create_task(coder.run(str(at), session=session))
    if dice.random() < 0.6:
        await asyncio.sleep(dice.choice((0, 0, 0.001, 0.003, 0.01)))
        turn.cancel()
        if dice.random() < 0.3:
            await asyncio.sleep(0)
            turn.cancel()
    try:
        return await turn
    except asyncio.CancelledError:
        return "cancelled"
return await asyncio.gather(*(one(at) for at in range(120)))
""",
    )
    naps = [dice.choice((0, 0, 0.001, 0.003, 0.01)) for _ in range(120)]

    def turns(ask: Ask) -> Any:
        at = int(ask.params["prompt"])
        if ask.cancelled.wait(naps[at]) and at % 3:
            raise Refused("Cancelled")
        return {"text": f"answer {at}"}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        run = started(daemon, at, task=str(seed), agents={"coder": "a0"})
        said = run.result()["value"]
        for at_, one in enumerate(said):
            assert one in (f"answer {at_}", "cancelled"), seed
        assert "cancelled" in said
        assert any(one != "cancelled" for one in said)


def test_a_call_whose_connection_is_lost_fails_and_is_not_sent_again(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-014."""
    at = flow(
        tmp_path,
        """
try:
    await work.exec(["lost"])
except FlowRuntimeError as error:
    first = str(error)
return first, (await work.exec(["ls"])).returncode
""",
    )

    def loses(ask: Ask) -> Any:
        if ask.params["argv"] == ["lost"]:
            for one in list(daemon.connections):
                if one is not daemon.taker:
                    one.shutdown(socket.SHUT_RDWR)
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.exec"] = loses
        run = started(daemon, at, agents={"coder": "a0"})
        first, status = run.result()["value"]
        assert "env.exec" in first
        assert status == 0
        assert [one["argv"] for one in daemon.seen("env.exec")] == [["lost"], ["ls"]]


# --------------------------------------------------------------------------- blobs and lines


def test_what_a_line_cannot_carry_goes_whole_both_ways(tmp_path: Path) -> None:
    """REQ-FLOW-018, INV-FLOW-006, INV-FLOW-009: 100 payloads of random sizes and texts."""
    seed, _ = seeded()
    at = flow(
        tmp_path,
        """
import hashlib, random
dice = random.Random(int(task))
alphabet = ["a", "\\n", '"', "\\\\", "é", "語", "😀", "\\x00", '{"$blob":1}']
sizes = [0, 1, 45055, 45056, 45057, 65000, 65300, 65535, 65536, 65537, 90112, 200000]
async def one(at):
    size = sizes[at] if at < len(sizes) else int(2 ** dice.uniform(0, 18))
    if at % 2:
        data = dice.randbytes(size)
        await work.write(f"f{at}", data)
        assert await work.read(f"f{at}") == data, at
        return None
    text = "".join(dice.choices(alphabet, k=size // 2 + 1))
    ran = await work.exec(["echo", text])
    assert json.loads(ran.stdout) == ["echo", text], at
for start in range(0, 100, 5):
    await asyncio.gather(*(one(at) for at in range(start, start + 5)))
""",
    )
    files: dict[str, str] = {}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.write"] = lambda ask: files.update(
            {ask.params["path"]: ask.params["data"]}
        )
        daemon.on["env.read"] = lambda ask: {"data": files[ask.params["path"]]}
        run = started(daemon, at, task=str(seed), agents={"coder": "a0"})
        assert run.result(120) == {"value": None}, seed
        assert daemon.blobs
        assert all(one.get("closed") for one in daemon.blobs.values())


def test_a_call_given_up_leaves_no_blob_behind(tmp_path: Path) -> None:
    """REQ-FLOW-017, REQ-FLOW-018: read in part, answered as it is given up, or written in part."""
    at = flow(
        tmp_path,
        """
async def gives_up(waiting):
    task = asyncio.ensure_future(waiting)
    await asyncio.sleep(0.3)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return True
    return False
return [
    await gives_up(work.read("read in part")),
    await gives_up(work.read("crossing")),
    await gives_up(work.write("written in part", b"x" * 100_000)),
]
""",
    )

    def reads(ask: Ask) -> Any:
        if ask.params["path"] == "crossing":
            assert ask.cancelled.wait(30)
        return {"data": base64.b64encode(b"x" * 100_000).decode()}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.read"] = reads
        daemon.on["blob.read"] = Ask.held
        daemon.on["blob.write"] = Ask.held
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": [True] * 3}
        assert len(daemon.blobs) == 3
        assert all(one.get("closed") for one in daemon.blobs.values())


@pytest.mark.parametrize("held", ["blob.create", "blob.close"])
def test_a_call_given_up_between_its_lines_leaves_no_blob_behind(
    tmp_path: Path, held: str
) -> None:
    """REQ-FLOW-017, REQ-FLOW-018: as its first blob is made, or let go of with its answer here."""
    at = flow(
        tmp_path,
        """
task = asyncio.ensure_future(work.exec(["x" * 100_000]))
await asyncio.sleep(0.3)
task.cancel()
try:
    await task
except asyncio.CancelledError:
    return True
""",
    )
    crossed: list[str] = []

    def crosses(ask: Ask) -> Any:
        if not crossed:
            crossed.append(ask.method)
            assert ask.cancelled.wait(30)
        return daemon._blobs(ask.method, ask.params)  # noqa: SLF001 -- as it does itself

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.exec"] = lambda _: {
            "returncode": 0,
            "stdout": "x" * 100_000,
            "stderr": "",
        }
        daemon.on[held] = crosses
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": True}
        assert crossed == [held]
        assert len(daemon.blobs) == (1 if held == "blob.create" else 2)
        assert all(one.get("closed") for one in daemon.blobs.values())


def test_a_long_call_given_up_before_it_begins_leaves_no_blob_behind(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-017, REQ-FLOW-018."""
    at = flow(tmp_path, "print('ran')")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        with daemon.lock:
            run = started(daemon, at, task="x" * 100_000, agents={"coder": "a0"})
            daemon.tells("rpc.cancel", id=run.id)
        with pytest.raises(Failed) as failed:
            run.result()
        assert failed.value.kind == "Cancelled"
        daemon.call("flow.describe", at=str(at), entry="main").result()
        assert daemon.blobs
        waited(lambda: all(one.get("closed") for one in daemon.blobs.values()))
        assert "ran" not in worker.log


def test_a_blob_that_is_not_what_it_is_called_is_refused(tmp_path: Path) -> None:
    """INV-FLOW-009: 150 blobs, most of them not the bytes their names state."""
    seed, dice = seeded()
    at = flow(
        tmp_path,
        """
said = []
for at in range(150):
    try:
        said.append((await work.read(str(at))).hex())
    except FlowRuntimeError as error:
        said.append(type(error).__name__)
return said
""",
    )
    wanted: list[str] = []

    def reads(ask: Ask) -> Any:
        del ask
        data = dice.randbytes(dice.randint(1, 400))
        name = daemon.keeps(data)
        held = daemon.blobs[name["id"]]["data"]
        wrong = dice.choice(["", "byte", "short", "long", "size", "sha256"])
        if wrong == "byte":
            held[dice.randrange(len(data))] ^= 1 << dice.randrange(8)
        elif wrong == "short":
            del held[dice.randrange(len(data)) :]
        elif wrong == "long":
            held += b"x"
            name["size"] += 1
        elif wrong == "size":
            name["size"] += dice.choice([-1, 1])
        elif wrong == "sha256":
            name["sha256"] = dice.randbytes(32).hex()
        wanted.append("FlowRuntimeError" if wrong else data.hex())
        return {"data": {"$blob": name}}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.read"] = reads
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result(120) == {"value": wanted}, seed
        daemon.wrong = [one for one in daemon.wrong if "env.read" not in one]


def test_a_task_too_long_for_a_line_and_a_value_likewise(tmp_path: Path) -> None:
    """REQ-FLOW-018, REQ-FLOW-015: each item of `worker.take` by its own method's shape."""
    at = flow(tmp_path, "return {'task': task, 'n': [1.5, None, {'$blob': task[:3]}]}")
    task = "語" * 100_000
    said = value(at, tmp_path / "home", task=task, agents={"coder": "a0"})
    assert said == {"task": task, "n": [1.5, None, {"$blob": "語語語"}]}


def test_text_with_no_utf8_and_numbers_json_has_not(tmp_path: Path) -> None:
    """REQ-FLOW-018."""
    at = flow(
        tmp_path,
        "said = await coder.run('\\udc80a', session=await coder.spawn())\n"
        "return [said, float('inf'), {'x': {1, }.__class__}]",
    )
    said = value(at, tmp_path / "home", agents={"coder": "a0"})
    assert said[0] == "said \ufffda"
    assert said[1] == "Infinity"
    assert said[2] == {"x": "<class 'set'>"}


# ----------------------------------------------------------------------------------- errors


def test_errors_are_raised_again_as_their_class(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
async def tried(path):
    try:
        await work.read(path)
    except asyncio.CancelledError:
        return ["cancelled"]
    except Exception as error:
        held = [type(error).__name__, str(error)]
        for name in ("own", "stdout", "stderr", "returncode"):
            if hasattr(error, name):
                held.append(getattr(error, name))
        return [*held, [one.__name__ for one in (OSError, FileNotFoundError,
            PermissionError, TimeoutError, ValueError, TypeError) if isinstance(error, one)]]
return [await tried(one) for one in json.loads(task)]
""",
    )
    refusals: dict[str, tuple[str, dict[str, Any]]] = {
        "own": ("CostExceeded", {"own": True}),
        "not own": ("CostExceeded", {"own": False}),
        "late": ("EnvCommandTimeout", {"stdout": "1\n", "stderr": ""}),
        "failed": ("EnvCommandFailed", {"returncode": 3, "stdout": "a", "stderr": "b"}),
        "missing": ("EnvFileNotFound", {}),
        "denied": ("EnvPermissionDenied", {}),
        "value": ("ValueError", {}),
        "type": ("TypeError", {}),
        "conflict": ("Conflict", {}),
        "not found": ("NotFound", {}),
        "cancelled": ("Cancelled", {}),
        "long": ("SessionError", {"message": "long" * 5000}),
    }

    def refuses(ask: Ask) -> Any:
        kind, data = refusals[ask.params["path"]]
        refused = Refused(kind, "why")
        refused.data = data
        raise refused

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.read"] = refuses
        run = started(
            daemon, at, task=json.dumps(list(refusals)), agents={"coder": "a0"}
        )
        said = dict(zip(refusals, run.result()["value"], strict=True))
    assert said["own"][:3] == ["CostExceeded", "why", True]
    assert said["not own"][2] is False
    assert said["late"][2:4] == ["1\n", ""]
    assert "TimeoutError" in said["late"][-1]
    assert said["failed"][2:5] == ["a", "b", 3]
    assert "FileNotFoundError" in said["missing"][-1]
    assert "PermissionError" in said["denied"][-1]
    assert said["value"] == ["ValueError", "why", ["ValueError"]]
    assert said["type"] == ["TypeError", "why", ["TypeError"]]
    assert said["conflict"][0] == "FlowRuntimeError"
    assert said["not found"][0] == "FlowRuntimeError"
    assert said["cancelled"] == ["cancelled"]
    assert said["long"][:2] == ["SessionError", "long" * 5000]


@pytest.mark.parametrize(
    ("body", "kind", "says"),
    [
        ("raise Stuck('no way on')", "HarnessError", {}),
        ("raise KeyError('x')", "Raised", {"type": "KeyError"}),
        ("raise Odd('x')", "Raised", {"type": "demo.Odd"}),
        ("raise SystemExit(3)", "Raised", {"type": "SystemExit"}),
        ("raise asyncio.CancelledError", "Cancelled", {}),
        ("raise SessionError('x' * 9000)", "SessionError", {"message": "x" * 9000}),
        ("raise Spent('x')", "CostExceeded", {}),
    ],
)
def test_what_a_flow_raises_is_said_as_the_class_it_is(
    tmp_path: Path, body: str, kind: str, says: dict[str, Any]
) -> None:
    """REQ-FLOW-019."""
    classes = (
        "class Stuck(HarnessError): ...",
        "class Spent(SessionError, CostExceeded): ...",
        "class Odd(Exception):\n    def __str__(self): raise RuntimeError",
    )
    at = flow(tmp_path, body, *classes)
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"coder": "a0"})
        with pytest.raises(Failed) as failed:
            run.result()
    assert failed.value.kind == kind
    assert says.items() <= failed.value.data.items()
    if kind == "Raised":
        assert "raise " in failed.value.data["traceback"]


@pytest.mark.parametrize(
    ("body", "kind", "says"),
    [
        ("raise Stop('no')", "CostExceeded", {"refused": ""}),
        ("raise Refused('no') from HarnessThrottled('busy')", "Raised", HELD_UP),
        ("raise Refused('no') from Stuck('busy')", "Raised", HELD_UP),
        ("raise Refused('no') from CostExceeded('over')", "Raised", {"refused": ""}),
        ("raise Refused('no') from KeyError('x')", "Raised", {"refused": ""}),
        ("raise Refused('no')", "Raised", {"refused": ""}),
        (
            "raise Refused('no') from failed(7)",
            "Raised",
            {"refused": "EnvCommandFailed", "returncode": 7},
        ),
        ("raise HarnessThrottled('busy') from Refused('no')", "HarnessThrottled", None),
        ("raise Alike('no')", "Raised", None),
    ],
)
def test_a_refusal_of_a_flows_own_names_what_it_was_raised_from(
    tmp_path: Path, body: str, kind: str, says: dict[str, Any] | None
) -> None:
    """REQ-FLOW-034."""
    classes = (
        "from hmz.sdk import Refused",
        "class Stop(Refused, CostExceeded): ...",
        "class Stuck(HarnessThrottled): ...",
        "class Alike(ValueError): ...",
        "Alike.__name__ = 'Refused'",
        "def failed(code):",
        "    error = EnvCommandFailed('it did not work')",
        "    error.returncode = code",
        "    return error",
    )
    at = flow(tmp_path, body, *classes)
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"coder": "a0"})
        with pytest.raises(Failed) as failed:
            run.result()
    data = failed.value.data
    assert failed.value.kind == kind
    said = {one: data[one] for one in ("refused", "returncode") if one in data}
    assert said == (says or {})


@pytest.mark.parametrize(
    ("body", "cause"),
    [
        ("return 1", None),
        ("raise CostExceeded('over')", "spent"),
        ("raise Over('over')", "spent"),
        ("raise asyncio.CancelledError", "cancelled"),
        ("await asyncio.sleep(3600)", "cancelled"),
        ("raise SessionError('lost')", "raised"),
        ("raise KeyError('x')", "raised"),
        (
            "try: raise CostExceeded('over')\n    except CostExceeded: raise KeyError('x')",
            "raised",
        ),
    ],
)
def test_a_called_flow_that_did_not_return_says_why(
    tmp_path: Path, body: str, cause: str | None
) -> None:
    """REQ-FLOW-030."""
    at = flow(
        tmp_path,
        """
called = asyncio.create_task(load(":inner")("x", agents={}, envs={}, params={}))
await asyncio.wait([called], timeout=0.5)
called.cancel()
await asyncio.wait([called])
""",
        "class Over(SessionError, CostExceeded): ...",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        f"    {body}",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        started(daemon, at, agents={"coder": "a0"}).result()
        inner, outer = daemon.seen("call.end")
    assert (inner["ok"], inner.get("cause")) == (cause is None, cause)
    assert outer["ok"] is True
    assert "cause" not in outer


def test_a_called_flow_closed_where_it_stood_was_cancelled(tmp_path: Path) -> None:
    """REQ-FLOW-030."""
    at = flow(
        tmp_path,
        """
called = load(":inner")("x", agents={}, envs={}, params={})
while True:
    waits = called.send(None)
    if BEGAN: break
    waits._asyncio_future_blocking = False
    await asyncio.wait([waits])
called.close()
""",
        "BEGAN = []",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    BEGAN.append(task)",
        "    await asyncio.sleep(3600)",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        started(daemon, at, agents={"coder": "a0"}).result()
        waited(lambda: len(daemon.seen("call.end")) == 2)
        ended = [(one["ok"], one.get("cause")) for one in daemon.seen("call.end")]
    assert sorted(ended, key=str) == [(False, "cancelled"), (True, None)]


# --------------------------------------------------------------------- deadlines and the end


def test_a_subflow_over_its_time_raises_in_its_caller(tmp_path: Path) -> None:
    """REQ-FLOW-029."""
    at = flow(
        tmp_path,
        """
sub = load(":inner")
said = []
for budget in (1, None):
    try:
        await sub("x", agents={}, envs={}, params={}, budget=budget and Budget(duration=60))
    except DurationExceeded as error:
        said.append(str(error))
said.append(asyncio.current_task().cancelling())
return said
""",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams, ctx):",
        "    if ctx.depth == 2: await load(':inner')('y', agents={}, envs={}, params={})",
        "    await asyncio.sleep(3600)",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"coder": "a0"})
        for count in (2, 4):
            daemon.until("call.begin", count + 1)
            call = list(daemon.model.calls)[count - 1]
            daemon.tells("call.expire", call=call, message=f"60 s are up {count}")
        assert run.result() == {"value": ["60 s are up 2", "60 s are up 4", 0]}
        # A call whose beginning was given up is ended behind the back of the one that made it.
        ended = daemon.seen("call.end")
        assert sorted(one["ok"] for one in ended) == [False] * 4 + [True]
        causes = [one["cause"] for one in ended if not one["ok"]]
        assert set(causes) == {"spent", "cancelled"}
        # One that names a call which has ended changes nothing.
        assert daemon.seen("call.begin")[1]["budget"]["duration"] == 60


def test_a_deadline_that_arrives_before_its_call_is_kept_for_it(tmp_path: Path) -> None:
    """REQ-FLOW-029."""
    at = flow(
        tmp_path,
        """
try:
    await load(":inner")("x", agents={}, envs={}, params={})
except DurationExceeded as error:
    return str(error)
""",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    print('inner ran on')",
        "    await asyncio.sleep(3600)",
        main="__init__:main",
        inner="__init__:inner",
    )

    def begins(ask: Ask) -> Any:
        said = daemon.model.answers(ask)
        if "digest" in ask.params:
            daemon.tells("call.expire", call=said["call"], message="late already")
            waited(lambda: daemon.taken)
            time.sleep(0.2)
        return said

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["call.begin"] = begins
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": "late already"}


@pytest.mark.parametrize("waits", [True, False])
def test_a_call_that_begins_under_one_out_of_time_never_runs(
    tmp_path: Path, *, waits: bool
) -> None:
    """REQ-FLOW-029: one its caller left in a task, begun as the caller's time was up."""
    at = flow(
        tmp_path,
        """
try:
    await load(":inner")(task, agents={}, envs={}, params={})
except DurationExceeded as error:
    (came,) = await asyncio.gather(*LEFT, return_exceptions=True)
    return [str(error), type(came).__name__]
""",
        "LEFT = []",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    last = load(':last')('y', agents={}, envs={}, params={})",
        "    LEFT.append(asyncio.create_task(last))",
        "    try:",
        "        await asyncio.sleep(3600)",
        "    finally:",
        "        if task == 'waits': await asyncio.wait(LEFT)",
        "@flow",
        "async def last(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    print('last ran on')",
        main="__init__:main",
        inner="__init__:inner",
        last="__init__:last",
    )

    def begins(ask: Ask) -> Any:
        said = daemon.model.answers(ask)
        if ask.params["task"] == "y":
            above = ask.params["parent"]
            daemon.tells("call.expire", call=above, message="time is up")
            waited(lambda: daemon.taken)
            if waits:
                time.sleep(0.2)
            else:
                daemon.until("call.end")
                time.sleep(0.2)
        return said

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["call.begin"] = begins
        task = "waits" if waits else "leaves"
        run = started(daemon, at, task=task, agents={"coder": "a0"})
        came = "CancelledError" if waits else "FlowCancelled"
        assert run.result() == {"value": ["time is up", came]}
        assert "ran on" not in worker.log
        ended = [one["ok"] for one in daemon.seen("call.end")]
        assert sorted(ended) == [False, False, True]


def test_the_epics_own_deadline_names_the_call_of_flow_run(tmp_path: Path) -> None:
    """REQ-FLOW-029."""
    at = flow(tmp_path, "await asyncio.sleep(3600)")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"coder": "a0"})
        daemon.until("call.begin")
        daemon.tells("call.expire", call="epic", message="the epic is over")
        with pytest.raises(Failed, match="the epic is over") as failed:
            run.result()
        assert failed.value.kind == "DurationExceeded"


def test_deadlines_in_any_order_end_the_calls_they_name_alone(tmp_path: Path) -> None:
    """REQ-FLOW-029: 120 calls, each with a deadline before, under or after it, or none."""
    seed, dice = seeded()
    at = flow(
        tmp_path,
        """
sub = load(":inner")
global EARLY
EARLY = set(json.loads(task))
async def one(at):
    try:
        return await sub(str(at), agents={}, envs={}, params={})
    except DurationExceeded as error:
        return f"over {error}"
return await asyncio.gather(*(one(at) for at in range(120)))
""",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    # One its deadline is said of first would otherwise be over before it is heard of.",
        "    await asyncio.sleep(3600 if task in EARLY else 0.05)",
        "    return task",
        main="__init__:main",
        inner="__init__:inner",
    )
    when = [dice.choice(("before", "under", "after", "never")) for _ in range(120)]
    ended = threading.Event()

    def begins(ask: Ask) -> Any:
        said = daemon.model.answers(ask)
        if "digest" not in ask.params:
            return said
        at_ = int(ask.params["task"])
        if when[at_] == "before":
            daemon.tells("call.expire", call=said["call"], message=str(at_))
            time.sleep(dice.choice((0, 0.01)))
        elif when[at_] == "under":
            late = dice.uniform(0, 0.06)
            tell = {"call": said["call"], "message": str(at_)}
            threading.Timer(late, daemon.tells, ("call.expire",), tell).start()
        return said

    def ends(ask: Ask) -> Any:
        begun = daemon.model.calls[ask.params["call"]]
        if "digest" in begun and when[int(begun["task"])] == "after":
            daemon.tells("call.expire", call=ask.params["call"], message="too late")
        elif "digest" not in begun:
            ended.set()

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["call.begin"] = begins
        daemon.on["call.end"] = ends
        early = [str(at_) for at_, one in enumerate(when) if one == "before"]
        run = started(daemon, at, task=json.dumps(early), agents={"coder": "a0"})
        said = run.result()["value"]
        for at_, one in enumerate(said):
            expected = {
                "before": (f"over {at_}",),
                "under": (f"over {at_}", str(at_)),
                "after": (str(at_),),
                "never": (str(at_),),
            }[when[at_]]
            assert one in expected, (seed, at_, when[at_])
        assert ended.is_set()


def test_what_a_flow_leaves_running_is_ended_and_may_still_write_its_state(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-032, REQ-FLOW-030."""
    at = flow(
        tmp_path,
        """
async def left():
    try:
        await asyncio.sleep(3600)
    finally:
        await asyncio.sleep(0.05)
        ctx.state["done"] = True
        asyncio.create_task(later())
async def later():
    try:
        await asyncio.sleep(3600)
    finally:
        ctx.state["later"] = True
global KEPT
KEPT = asyncio.create_task(left())
await asyncio.sleep(0)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"coder": "a0"})
        assert run.result() == {"value": None}
        assert daemon.kept[None] == {"done": "true", "later": "true"}
        assert daemon.order("call.end", "state.set", "worker.done") == [
            "call.end",
            "state.set",
            "state.set",
            "worker.done",
        ]


# --------------------------------------------------------------------------------- profiles


@pytest.mark.parametrize("raises", [False, True])
def test_a_profile_asked_for_is_handed_over_before_the_answer(
    tmp_path: Path, *, raises: bool
) -> None:
    """REQ-FLOW-031."""
    at = flow(
        tmp_path,
        f"""
import time
def busy():
    until = time.monotonic() + 0.2
    while time.monotonic() < until: pass
busy()
await asyncio.sleep(0.2)
if {raises}: raise ValueError
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        before = time.time()
        run = started(daemon, at, agents={"coder": "a0"}, profile=True)
        if raises:
            with pytest.raises(Failed):
                run.result()
        else:
            run.result()
        order = daemon.order("profile.write", "worker.done")
        assert order == ["profile.write", "worker.done"]
        (said,) = daemon.seen("profile.write")
    samples = said["samples"]
    file = str(at / "__init__.py")
    busy = [one for one in samples if one["stack"][-1].startswith("busy ")]
    slept = [one for one in samples if any("sleep " in name for name in one["stack"])]
    for held in (busy, slept):
        assert 0.1 < sum(one["dt"] for one in held) < 2
        assert all(one["stack"][0].startswith(f"main {file}:") for one in held)
    assert all(before - 1 < one["t"] < time.time() for one in samples)


@pytest.mark.parametrize("asked", [False, True])
def test_a_profile_not_asked_for_or_not_kept_changes_nothing(
    tmp_path: Path, *, asked: bool
) -> None:
    """REQ-FLOW-031: nor is a run sampled that nobody asked a profile of."""
    at = flow(
        tmp_path,
        """
import threading
await asyncio.sleep(0.05)
return sorted(one.name for one in threading.enumerate())
""",
    )

    def refuses(ask: Ask) -> Any:
        raise Refused("InternalError", ask.method)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["profile.write"] = refuses
        run = started(daemon, at, agents={"coder": "a0"}, profile=asked)
        threads = run.result()["value"]
        assert any("profile" in name for name in threads) == asked, threads
        assert len(daemon.seen("profile.write")) == asked


def test_no_line_is_over_its_length_whatever_a_flow_says(tmp_path: Path) -> None:
    """INV-FLOW-006: 120 random messages about as long as a line may be."""
    seed, _ = seeded()
    at = flow(
        tmp_path,
        f"""
import random
dice = random.Random(int(task))
for at in range(120):
    size = {LONGEST} - dice.randrange(0, 400)
    fill = dice.choice(["a", "é", "語", '"', "\\n"])
    wide = len(json.dumps(fill, ensure_ascii=False)[1:-1].encode())
    ctx.state["k"] = (fill * size)[: size // wide]
return ctx.state["k"]
""",
    )
    # The daemon of the test refuses any line that is too long.
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, task=str(seed), agents={"coder": "a0"})
        assert run.result(120)["value"], seed
        assert len(daemon.seen("state.set")) == 120
        assert daemon.kept[None]["k"] == daemon.seen("state.set")[-1]["value"]
