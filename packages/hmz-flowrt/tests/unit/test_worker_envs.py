"""The environments, pools and people a flow worker hands a flow."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

import pydantic
import pytest

from hmz.flows import OutworlderAway
from hmz.flows._internal.answers import away_answer
from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    handle,
    package,
    seeded,
    started,
    value,
    waited,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

ENVS = """
from pathlib import PurePosixPath
class Box(Env, BashEnvMixin, FilesEnvMixin, GitWorktreeEnvMixin, ScratchDirEnvMixin,
          TemporaryClonedDirEnvMixin, CPUEnvMixin):
    _cpu_count = 2
class Bare(LocalEnv): ...
class Plain(Env): ...
class Envs(EnvCollection):
    box: Box
    bare: Bare
    plain: Plain
class Bench(Env, ShellEnvMixin, GPUEnvMixin, MemoryEnvMixin):
    _gpu_count = 1
    _memory = 1024
class Benches(EnvPool[Bench], GPUEnvPoolMixin):
    max_gpu_count = 4
    total_gpu_count = 6
class Pools(EnvPoolCollection):
    benches: Benches
class Person(AgentCollection):
    person: Outworlder
@flow
async def main(task, *, agents: Person, envs: Envs, params: FlowParams, pools: Pools, ctx):
    box, bare, plain, benches = envs["box"], envs["bare"], envs["plain"], pools["benches"]
    person = agents["person"]
    async def refused(making):
        try:
            if callable(making): making()
            else: await making
        except Exception as error:
            return type(error).__name__
"""
GIVEN: dict[str, Any] = {
    "envs": {"box": "e0", "plain": "e0"},
    "pools": {"benches": "p0"},
}


def flow(at: Path, body: str, *rest: str, **entries: Any) -> Path:
    lines = body.strip("\n").splitlines()
    return package(
        at / "demo",
        ENVS + "\n".join(f"    {one}" for one in lines) + "\n" + "\n".join(rest),
        **entries,
    )


# ---------------------------------------------------------------------------- environments


def test_commands_run_as_they_are_asked_for(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
status, out, err = await box.exec(["ls", "-l"])
await box.exec("echo $X", timeout=3)
await box.exec(script="true", timeout=float("inf"))
await box.exec(argv=("true",))
await box.exec([PurePosixPath("/bin/true"), "x"])
await box.shell("false")
said = []
try:
    await box.exec(["false", "x"], check=True)
except EnvCommandFailed as error:
    said = [error.returncode, error.stdout, error.stderr, str(error)]
try:
    await box.exec([])
except ValueError as error:
    said.append(str(error))
refusals = [await refused(one) for one in (
    box.exec(), box.exec([]), box.exec("a", script="b"), box.exec(["a"], timeout=-1),
    box.exec(["a"], timeout=float("nan")), box.exec(["a", 1]), box.shell(["a"]), plain.exec(["a"]),
    bare.shell("a"))]
return [status, said, refusals]
""",
    )

    def ran(ask: Ask) -> Any:
        code = 3 if ask.params.get("argv", [""])[0] == "false" else 0
        return {"returncode": code, "stdout": "o", "stderr": "e"}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.exec"] = ran
        status, said, refusals = started(daemon, at, **GIVEN).result()["value"]
        assert status == 0
        assert said[:3] == [3, "o", "e"]
        assert "'false x' exited with status 3" in said[3]
        assert said[4] == "a command to run is at least a program"
        assert refusals == [
            "TypeError",
            "ValueError",
            "TypeError",
            "ValueError",
            "ValueError",
            "TypeError",
            "TypeError",
            "CapabilityNotGranted",
            "CapabilityNotGranted",
        ]
        asked = [
            {key: one[key] for key in ("argv", "script", "timeout") if key in one}
            for one in daemon.seen("env.exec")
        ]
        assert asked == [
            {"argv": ["ls", "-l"], "timeout": 0},
            {"script": "echo $X", "timeout": 3},
            {"script": "true", "timeout": 0},
            {"argv": ["true"], "timeout": 0},
            {"argv": ["/bin/true", "x"], "timeout": 0},
            {"script": "false", "timeout": 0},
            {"argv": ["false", "x"], "timeout": 0},
        ]


def test_variables_files_and_snapshots(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
await box.setenv("A", "1")
await box.setenv("B", None)
await box.write("f", b"\\x00\\xff")
ref = await box.snapshot("n")
await box.rewind(ref)
return [await box.environ(), await box.getenv("A"), await box.getenv("none"),
    list(await box.read("f")), ref, await box.snapshots(), box.cpu_count, box.available,
    [await refused(one) for one in (box.setenv("a=b", "x"), box.setenv("a", 3),
        box.getenv(""), plain.read("f"), plain.snapshot(), plain.environ())]]
""",
    )

    def ran(ask: Ask) -> Any:
        assert ask.params["argv"] == ["env", "-0"]
        return {"returncode": 0, "stdout": "A=1\0C=x=\ny\0", "stderr": ""}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.exec"] = ran
        daemon.on["env.read"] = lambda ask: {
            "data": daemon.seen("env.write")[0]["data"]
        }
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said[:8] == [
            {"A": "1", "C": "x=\ny"},
            "1",
            None,
            [0, 255],
            "refs/hmz/n",
            ["refs/hmz/x"],
            64,
            True,
        ]
        assert said[8] == ["ValueError"] * 3 + ["CapabilityNotGranted"] * 3
        assert (
            daemon.seen("env.write")[0]["data"] == base64.b64encode(b"\0\xff").decode()
        )
        assert [one["value"] for one in daemon.seen("env.setenv")] == ["1", None]


def test_a_variable_no_text_can_hold_is_refused(tmp_path: Path) -> None:
    """REQ-FLOW-019: rather than given another name or another value."""
    at = flow(
        tmp_path,
        """
said = []
for name, value in (("A\\udc80", "x"), ("A\\udc80", None), ("A", "x\\udc80")):
    try:
        await box.setenv(name, value)
    except ValueError as error:
        said.append(type(error).__name__)
await box.setenv("A", "\\u00e9")
return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == ["UnicodeEncodeError"] * 3
        told = [(one["name"], one["value"]) for one in daemon.seen("env.setenv")]
        assert told == [("A", "\u00e9")]


def test_a_file_is_written_with_whatever_bytes_are_made_of(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
for one in (bytearray(b"ab"), memoryview(b"ab"), [97, 98], (one for one in (97, 98))):
    await box.write("f", one)
try:
    await box.write("f", "ab")
except TypeError as why:
    return str(why)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == "string argument without an encoding"
        written = [base64.b64decode(one["data"]) for one in daemon.seen("env.write")]
        assert written == [b"ab"] * 4


def test_what_is_no_path_and_no_name_is_refused(tmp_path: Path) -> None:
    """REQ-FLOW-019: as the call is awaited, and rather than taken by how it is printed."""
    at = flow(
        tmp_path,
        """
import enum
class At(str, enum.Enum):
    F = "f"
said = []
async def tells(making):
    try:
        await making
    except Exception as error:
        said.append(f"{type(error).__name__}: {error}")
for wrong in (None, 3, b"f", "\\ud800"):
    await tells(box.read(wrong))
    await tells(box.write(wrong, b""))
    await tells(box.derive_subdir(subdir=wrong))
    await tells(box.derive_scratch(wrong))
    await tells(box.derive_temp_clone(wrong))
    await tells(box.destroy_scratch(wrong))
    await tells(box.destroy_temp_clone(wrong))
    await tells(box.rewind(wrong))
for wrong in (3, "", "-f", "a\\0b"):
    await tells(box.derive_worktree(ref=wrong))
await tells(box.derive_worktree(dir=3))
await tells(box.snapshot(3))
await tells(box.exec(["a", "\\ud800"]))
await tells(box.exec("\\ud800"))
for wrong in (None, "3", 10 ** 400):
    await tells(box.exec("a", timeout=wrong))
count = len(said)
await box.exec("a", timeout=True)
await box.write(At.F, b"")
await box.snapshot(b"n")
return [count, said]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        count, said = started(daemon, at, **GIVEN).result()["value"]
        a_path = (
            "TypeError: argument should be a str or an os.PathLike object where "
            "__fspath__ returns a str, not "
        )
        a_name = "TypeError: expected string or bytes-like object, got "
        no_text = "UnicodeEncodeError: 'utf-8' codec can't encode character '\\ud800'"
        for first, kind in ((0, "NoneType"), (8, "int"), (16, "bytes")):
            told = said[first : first + 8]
            assert told[:3] == [f"{a_path}{kind!r}"] * 3
            assert told[3:7] == [f"{a_name}{kind!r}"] * 4
        assert [one[: len(no_text)] for one in said[24:32]] == [no_text] * 8
        assert said[32:36] == [
            "AttributeError: 'int' object has no attribute 'strip'",
            "WorktreeError: '' is not a ref to check out",
            "WorktreeError: '-f' is not a ref to check out",
            "ValueError: embedded null byte",
        ]
        assert said[36] == f"{a_path}'int'"
        assert said[37] == (
            "TypeError: expected str, bytes or os.PathLike object, not int"
        )
        assert [one[: len(no_text)] for one in said[38:40]] == [no_text] * 2
        assert [one.split(":")[0] for one in said[40:]] == [
            "TypeError",
            "TypeError",
            "OverflowError",
        ]
        assert count == len(said) == 43
        assert [one["timeout"] for one in daemon.seen("env.exec")] == [1]
        assert not isinstance(daemon.seen("env.exec")[0]["timeout"], bool)
        assert [one["path"] for one in daemon.seen("env.write")] == ["f"]
        assert [one["name"] for one in daemon.seen("env.snapshot")] == ["n"]
        for method in ("env.read", "env.derive", "env.destroy", "env.rewind"):
            assert daemon.seen(method) == []


def test_derived_environments_are_released_as_their_block_is_left(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-009."""
    at = flow(
        tmp_path,
        """
class Scratch(Env, SubdirEnvMixin): ...
class Repo(Env, GitEnvMixin): ...
unused = box.derive_subdir(subdir="never")
kept = await box.derive_subdir(subdir=PurePosixPath("a/b"))
async with box.derive_worktree(ref="main", dir="/w") as tree:
    with tree:
        inside = str(current_env().workdir), current_env() is tree
try:
    async with box.derive_temp_clone("one") as clone:
        raise KeyError
except KeyError: pass
scratch = await box.derive_scratch("two", as_=Scratch)
await box.destroy_temp_clone("one")
await box.destroy_scratch("two")
twice = box.derive_subdir(subdir="x")
async with twice: pass
async def again():
    async with twice: pass
return [inside, kept.role, repr(kept), await refused(again()),
    await refused(box.derive_scratch("three", as_=Repo)),
    await refused(plain.derive_subdir(subdir="x")), await refused(scratch.derive_worktree())]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [
            ["/work", True],
            "box",
            "<env box: local:/work/subdir>",
            "RuntimeError",
            "CapabilityMissing",
            "CapabilityNotGranted",
            "CapabilityNotGranted",
        ]
        assert [one["how"] for one in daemon.seen("env.derive")] == [
            {"kind": "subdir", "subdir": "a/b"},
            {"kind": "worktree", "ref": "main", "dir": "/w"},
            {"kind": "temp_clone", "id": "one"},
            {
                "kind": "scratch",
                "id": "two",
                "capabilities": ["SubdirEnvMixin"],
            },
            {"kind": "subdir", "subdir": "x"},
        ]
        assert len(daemon.seen("env.release")) == 3
        assert [one["kind"] for one in daemon.seen("env.destroy")] == [
            "temp_clone",
            "scratch",
        ]


def test_an_environment_tells_what_its_machine_has(tmp_path: Path) -> None:
    """REQ-FLOW-037: whether or not its role asks for it, and each as it is read alone."""
    at = flow(
        tmp_path,
        """
amounts = "cpu_count", "memory", "gpu_count", "gpu_memory"
said = [getattr(plain, one) for one in amounts]
told = [box.cpu_count, bare.gpu_count, Box._cpu_count, Box.cpu_count, Bench.gpu_memory]
derived = [(await box.derive_subdir(subdir="x")).cpu_count]
async with benches.acquire() as one:
    derived.append(one.memory)
return [said, told, derived, hasattr(plain, "provider")]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        has = [64, 137438953472, 2, 25769803776]
        assert started(daemon, at, **GIVEN).result()["value"] == [
            has,
            [64, 2, 2, 1, 0],
            [64, 137438953472],
            False,
        ]
        asked = [(one["env"], one["of"]) for one in daemon.seen("env.amount")]
        assert [of for _, of in asked] == [
            *("cpu_count", "memory", "gpu_count", "gpu_memory"),
            *("cpu_count", "gpu_count", "cpu_count", "memory"),
        ]
        # Of the one it is read of: the first four of one, and every other of one of its own.
        assert len({env for env, _ in asked[:4]}) == 1
        assert len({env for env, _ in asked}) == 5


def test_an_amount_is_asked_for_only_as_it_is_read(tmp_path: Path) -> None:
    """REQ-FLOW-037: at each time, as what is known of a machine may be known later."""
    at = flow(
        tmp_path,
        """
import copy
await box.exec(["true"])
repr(box), copy.copy(box), box.machine
return [box.cpu_count, box.cpu_count]
""",
    )
    known = iter((1, 8))
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.amount"] = lambda _: {"amount": next(known)}
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [1, 8]
        assert len(daemon.seen("env.amount")) == 2


def test_a_daemon_that_tells_no_amount_is_said_to(tmp_path: Path) -> None:
    """REQ-FLOW-037: one of an earlier build, of which a wrong number is not made up."""
    at = flow(
        tmp_path,
        """
try:
    return box.cpu_count
except FlowRuntimeError as error:
    return str(error)
""",
    )

    def unknown(ask: Ask) -> Any:
        raise Refused("MethodNotFound", f"There is no method {ask.method}.")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.amount"] = unknown
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == "There is no method env.amount."


def test_a_driver_a_role_does_not_name_is_not_said_to_be_none(tmp_path: Path) -> None:
    """REQ-FLOW-013: what fills it is another matter, and not one the worker is told."""
    at = package(
        tmp_path / "demo",
        """
class Envs(EnvCollection):
    box: SshEnv
    plain: Env
@flow
async def main(task, *, agents: AgentCollection, envs: Envs, params: FlowParams):
    return [str(envs["box"].driver), hasattr(envs["plain"], "driver")]
""",
    )
    envs = {one: GIVEN["envs"][one] for one in ("box", "plain")}
    assert value(at, tmp_path / "home", envs=envs) == ["ssh", False]


def test_an_environment_is_copied_as_it_is(tmp_path: Path) -> None:
    """REQ-FLOW-013: a flow may keep one in what it copies."""
    at = flow(
        tmp_path,
        """
import copy
held = copy.copy(box)
return [held is box, held.role, held.cpu_count, held.machine == box.machine]
""",
    )
    assert value(at, tmp_path / "home", **GIVEN) == [False, "box", 64, True]


def test_a_block_is_the_default_in_the_task_it_is_entered_in(tmp_path: Path) -> None:
    """REQ-FLOW-009."""
    at = flow(
        tmp_path,
        """
def here(): return current_env().role
said, entered, left = [here()], asyncio.Event(), asyncio.Event()
async def other():
    said.append(here())
    with plain:
        entered.set()
        await left.wait()
        said.append(here())
with box:
    task = asyncio.create_task(other())
    await entered.wait()
    said.append(here())
    with bare: said.append(here())
    said.append(here())
    said.append(await load(":inner")("x", agents={}, envs={}, params={}))
    left.set()
    await task
    said.append(here())
return [*said, here(), hasattr(current_env(), "cpu_count")]
""",
        "@flow",
        "async def inner(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    try:",
        "        await current_env().exec(['ls'])",
        "    except CapabilityNotGranted: return current_env().role",
        main="__init__:main",
        inner="__init__:inner",
    )
    said = value(at, tmp_path / "home", **GIVEN)
    inner = "box"
    assert said == ["", "box", "box", "bare", "box", inner, "plain", "box", "", True]


def test_machines_are_equal_exactly_where_they_are_one(tmp_path: Path) -> None:
    """REQ-FLOW-008, INV-FLOW-003: 200 random pairs, held to the machines they are of."""
    seed, dice = seeded()
    machines = [f"m{dice.randrange(6)}" for _ in range(30)]
    at = flow(
        tmp_path,
        """
import random
dice = random.Random(int(task))
views = [await box.derive_subdir(subdir=str(at)) for at in range(30)]
held = [one.machine for one in views]
said = []
for _ in range(200):
    a, b, c = (dice.randrange(30) for _ in range(3))
    x, y, z = views[a].machine, held[b], held[c]
    assert x == held[a] and hash(x) == hash(held[a])
    assert (x == y) == (y == x) == (not x != y)
    assert not (x == y and y == z) or x == z
    assert not x == y or hash(x) == hash(y)
    said.append([a, b, x == y])
assert held[0] != "m0" and held[0] != None and len(set(held)) <= 6
return said
""",
    )

    def derives(ask: Ask) -> Any:
        said = daemon.model.answers(ask)
        return {**said, "machine": machines[int(ask.params["how"]["subdir"])]}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.derive"] = derives
        said = started(daemon, at, task=str(seed), **GIVEN).result()["value"]
        assert len(said) == 200
        for a, b, same in said:
            assert same == (machines[a] == machines[b]), seed


# ---------------------------------------------------------------------------------- pools


def test_a_pool_is_asked_for_what_its_roles_allow(tmp_path: Path) -> None:
    """REQ-FLOW-011."""
    at = flow(
        tmp_path,
        """
async with benches.acquire() as one:
    await one.exec(["nvidia-smi"])
    first = [one.gpu_count, one.memory, one.role]
two = await benches.acquire(gpu_count=4, memory=4096)
held = [two.gpu_count, two.memory]
await two.release()
return [first, held, *[await refused(one) for one in (
    lambda: benches.acquire(gpu_count=5), lambda: benches.acquire(gpu_count=0),
    lambda: benches.acquire(memory=1.5), lambda: benches.acquire(gpu_count=True))]]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [
            [2, 137438953472, "pool"],
            [2, 137438953472],
            "ValueError",
            "ValueError",
            "TypeError",
            "TypeError",
        ]
        first, second = daemon.seen("pool.acquire")
        assert first["amounts"] == {
            "cpu_count": 0,
            "memory": 1024,
            "gpu_count": 1,
            "gpu_memory": 0,
        }
        assert (second["amounts"]["gpu_count"], second["amounts"]["memory"]) == (
            4,
            4096,
        )
        assert len(daemon.seen("env.release")) == 2


def test_an_acquire_given_up_lets_go_of_what_came(tmp_path: Path) -> None:
    """REQ-FLOW-017: 100 acquires, cancelled at a random moment of theirs, leave none held."""
    seed, dice = seeded()
    at = flow(
        tmp_path,
        """
import random
dice = random.Random(int(task))
async def one():
    async def works():
        async with benches.acquire(): await asyncio.sleep(dice.choice((0, 0.005)))
    task = asyncio.create_task(works())
    await asyncio.sleep(dice.uniform(0, 0.02))
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return False
    return True
return sum(await asyncio.gather(*(one() for _ in range(100))))
""",
    )
    up: set[str] = set()
    naps = [dice.uniform(0, 0.015) for _ in range(100)]

    def acquires(ask: Ask) -> Any:
        if ask.cancelled.wait(naps.pop()) and dice.random() < 0.5:
            raise Refused("Cancelled")
        said = daemon.model.answers(ask)
        up.add(said["env"])
        return said

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["pool.acquire"] = acquires
        daemon.on["env.release"] = lambda ask: up.discard(ask.params["env"])
        run = started(daemon, at, task=str(seed), **GIVEN)
        assert 0 <= run.result()["value"] < 100
        waited(lambda: not up)


# ----------------------------------------------------------------------------- outworlders


def test_nobody_answers_what_has_no_default() -> None:
    """REQ-FLOW-028."""

    class Review(pydantic.BaseModel):
        ok: bool

    says = "^nobody is there to answer a Review, and it has no default$"
    with pytest.raises(OutworlderAway, match=says):
        away_answer(Review)


def test_a_person_is_asked_shown_and_away(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    at = flow(
        tmp_path,
        """
class Yes(pydantic.BaseModel):
    ok: bool = False
class Must(pydantic.BaseModel):
    ok: bool
session = await person.spawn(face=Face(html="<p>hi</p>", title="t"))
said = [await person.run("who?", session=session, context=[Markdown(text="ctx")])]
await person.show([Markdown(text="look")], session=session)
await person.show([], session=session)
said.append((await person.run("yes?", session=session, output_schema=Yes)).ok)
said.append(person.away)
said.append((await person.run("away", session=session, output_schema=Yes)).ok)
said.append(await person.run("away", session=session))
said.append(await refused(person.run("away", session=session, output_schema=Must)))
said.append(await refused(person.run("x", session=session, effort="high")))
said.append(await refused(person.run("x", session=session, harness_env=box)))
said.append(await refused(person.run("x", session=session, context="text")))
said.append(await refused(person.run("x", session=session, context=[3])))
said.append(await refused(person.run("x", session=3)))
said.append(await refused(person.run("x", session=session,
    context=[Markdown(text="x" * (16 << 20))])))
said.append(await refused(lambda: person.on_outworlder_run(None)))
return said
""",
    )

    def answers(ask: Ask) -> Any:
        if ask.params["prompt"] == "away":
            return {"away": True}
        if "output_schema" in ask.params:
            return {"value": {"ok": True}}
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["outworlder.run"] = answers
        daemon.on["outworlder.status"] = lambda ask: {"away": bool(ask)}
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [
            "heard who?",
            True,
            True,
            False,
            "",
            "OutworlderAway",
            "UnsupportedOperation",
            "UnsupportedOperation",
            "TypeError",
            "TypeError",
            "SessionError",
            "ValueError",
            "CapabilityNotGranted",
        ]
        (opened,) = daemon.seen("outworlder.open")
        assert (opened["face"]["html"], opened["face"]["title"]) == ("<p>hi</p>", "t")
        (shown,) = daemon.seen("outworlder.show")
        assert shown["context"][0]["type"] == "markdown"
        assert "look" in shown["context"][0].values()


def test_a_persons_answer_is_checked_by_the_flows_own_model(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    at = flow(
        tmp_path,
        """
class N(pydantic.BaseModel):
    n: int
    @pydantic.field_validator("n")
    @classmethod
    def positive(cls, value):
        if value == 13: raise KeyError("unlucky")
        if value < 0: raise ValueError("negative")
        return value
session = await person.spawn()
return (await person.run("n?", session=session, output_schema=N)).n
""",
    )

    def answers(ask: Ask) -> Any:
        def checked(value: Any, of: Any = ask.id) -> Any:
            return daemon.call("answer.check", ask=of, value=value).result()["errors"]

        (fault,) = checked({"n": -1})
        assert fault["path"] == ["n"]
        assert "negative" in fault["message"]
        assert checked({"n": 13})[0]["path"] == []
        assert checked("text")
        assert checked({"n": 3}) == []
        with pytest.raises(Failed) as failed:
            checked({"n": 3}, of=0)
        assert failed.value.kind == "NotFound"
        return {"value": {"n": 3}}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["outworlder.run"] = answers
        assert started(daemon, at, **GIVEN).result() == {"value": 3}


def test_an_outworlder_a_flow_made_is_answered_by_its_hook(tmp_path: Path) -> None:
    """REQ-FLOW-028, REQ-FLOW-022."""
    at = flow(
        tmp_path,
        """
class Yes(pydantic.BaseModel):
    ok: bool = False
made = Outworlder.new()
said = [made.away]
async def answers(params):
    said.append([params.prompt, params.ctx is ctx, [type(one).__name__ for one in params.context],
        params.face and params.face.title])
    if params.prompt == "bad": return OutworlderRunHookResult(output=3)
    return OutworlderRunHookResult(output=params.output_schema(ok=True)
        if params.output_schema else "text")
made.on_outworlder_run(answers)
said.append(await load(":inner")("x", agents={"person": made}, envs={}, params={}))
session = await made.spawn(face=Face(html="", title="t"))
said.append(await made.run("q", session=session, budget=Budget(output_tokens=1)))
said.append(await refused(made.run("bad", session=session)))
return [*said, made.away]
""",
        "@flow",
        "async def inner(task, *, agents: Person, envs: EnvCollection, params: FlowParams):",
        "    class Yes(pydantic.BaseModel):",
        "        ok: bool = False",
        "    person = agents['person']",
        "    session = await person.spawn()",
        "    said = await person.run('p', session=session, output_schema=Yes,",
        "        context=[Markdown(text='c')])",
        "    return [person.role, said.ok]",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [
            True,
            ["p", True, ["Markdown"], None],
            ["person", True],
            ["q", True, [], "t"],
            "text",
            ["bad", True, [], "t"],
            "OutputSchemaError",
            False,
        ]
        assert not daemon.seen("outworlder.run", "outworlder.open")
        checks = daemon.seen("call.check")
        main, inner = daemon.model.calls
        assert [one["call"] for one in checks] == [inner, main, main]
        assert "budget" in checks[1]


def test_each_outworlder_of_a_role_is_answered_by_its_own_hook(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    at = flow(
        tmp_path,
        """
def made(says):
    async def answers(params): return OutworlderRunHookResult(output=says)
    one = Outworlder.new()
    one.on_outworlder_run(answers)
    return one
people = [made("strict"), made("lenient")]
return await load(":inner")("x", agents={"people": people}, envs={}, params={})
""",
        "class People(AgentCollection):",
        "    people: list[Agent]",
        "@flow",
        "async def inner(task: str, agents: People):",
        "    return [await one.run('?', session=await one.spawn()) for one in agents.people]",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == ["strict", "lenient"]


def test_a_flow_env_role_works_where_the_flow_does(tmp_path: Path) -> None:
    """REQ-FLOW-009, REQ-FLOW-010, REQ-FLOW-011."""
    at = package(
        tmp_path / "demo",
        """
class Work(LocalEnv, ShellEnvMixin): ...
class Envs(EnvCollection):
    work: Work
@flow(env=Work)
async def main(task, *, agents: AgentCollection, envs: Envs, params: FlowParams):
    here = current_env()
    held = envs["work"]
    return [str(held.workdir), held.role, str(here.workdir), held.machine == here.machine]
""",
    )

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.model.envs["far"] = {
            **handle("far"),
            "workdir": "/far",
            "machine": "there",
        }
        daemon.model.envs["e0"] = daemon.model.envs["far"]
        run = started(daemon, at, flow_env="far", default_env="far")
        assert run.result() == {"value": ["/far", "work", "/far", True]}
        (begun,) = daemon.seen("call.begin")
        assert begun["flow_env"] == "far"
        assert begun["flow"]["flow_env"]["capabilities"]
