"""The process of an env driver, spoken to as `protocol/envdriver/` states, a toy driver in it.

Every line it writes is held to the contract as it is read (:class:`Owner`), and every test ends
by ending its input and finding it gone with status 0.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import signal
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor.transport import Road, Target

from .envdriver_process import (
    Asked,
    Owner,
    lives,
    package,
    request,
    until,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: What the toy writes down, a JSON list a line, is what a test reads of what was done.
MODULE = """
import asyncio
import json
import os
import subprocess
import sys
import threading
import time

from pydantic import Field, field_validator

from hmz.envdrivers import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    Resources,
    ResourceUnmet,
    Sandbox,
    hints,
    sharing,
)


def log(*said):
    with open(os.environ["TOY_LOG"], "a") as held:
        held.write(json.dumps(said) + "\\n")


log("imported")


class ToyConfig(Config):
    way: str = Field(default="", json_schema_extra=hints(label="Way", order=1))
    token: str = Field(default="", json_schema_extra=hints(secret=True))
    wait: float = 0.0

    @field_validator("way")
    @classmethod
    def _way(cls, value):
        if value == "refused":
            raise ValueError("that is no way")
        return value


class GoneError(EnvConnectionError):
    pass


class ShortError(ResourceUnmet):
    pass


RAISES = {
    "gone": lambda: GoneError("the wire is cut"),
    "short": lambda: ShortError("no GPU is left"),
    "unavailable": lambda: EnvUnavailable("no such place"),
    "key": lambda: KeyError("zone"),
    "timeout": lambda: TimeoutError(),
    "exit": lambda: SystemExit(3),
    "gives up": lambda: asyncio.CancelledError(),
}


class Driver:
    config = ToyConfig

    def __init__(self):
        log("made")
        self.open_ = {}
        self.closing = 0

    async def open(self, config, req):
        log("open", req.name, req.machine, req.workdir, req.cpu_count, sorted(req.needs),
            dict(req.labels))
        if config.way in RAISES:
            raise RAISES[config.way]()
        if req.name in self.open_:
            return self.open_[req.name]
        tell = req.progress or (lambda _: None)
        if config.way == "print":
            print("hello")
            subprocess.run(["echo", "echoed"], check=True)
            read = await asyncio.to_thread(
                subprocess.run, ["cat"], stdout=subprocess.PIPE, check=True
            )
            log("read", len(read.stdout))
        if config.way == "tells":
            tell("one")
            await asyncio.to_thread(tell, "two")
            threading.Timer(0.05, tell, ["late"]).start()
        if config.wait:
            tell("waiting")
            try:
                await asyncio.sleep(config.wait)
            except asyncio.CancelledError:
                log("cancelled", req.name)
                if config.way != "stubborn":
                    if config.way == "slow to stop":
                        await asyncio.sleep(0.3)
                    log("stopped", req.name)
                    raise
        box = Sandbox(
            handle=f"box-{req.name}",
            target="exec" if config.way in ("exec", "no exec") else "local",
            workdir=req.workdir,
            managed=config.way != "unmanaged",
            **({"resources": Resources(gpu_count=0)} if config.way == "said" else {}),
        )
        log("up", box.handle)
        self.open_[req.name] = box
        return box

    async def close(self, sandbox):
        log("close", sandbox.handle)
        for name, box in list(self.open_.items()):
            if box.handle == sandbox.handle:
                del self.open_[name]
        self.closing += 1
        if sandbox.handle == "box-hard" and self.closing == 1:
            raise EnvConnectionError("not now")
        await asyncio.sleep(0.02)
        log("closed", sandbox.handle)

    async def check(self, config):
        if config.wait:
            await asyncio.sleep(config.wait)
        if config.way == "labels":
            share = sharing.Share(None, None)
            marks = sharing.labels("m", "box", share)
            stale = sharing.stale(sharing.Allocation("one", labels=marks))
            return Check(ok=True, details={**marks, "stale": stale})
        if config.way == "details":
            return Check(
                ok=False,
                message="short",
                resources=Resources(cpu_count=2),
                details={
                    "version": 27.1,
                    "home": ["/", "root"],
                    "short": "a line",
                    "gpus": [0, "1", None],
                    "usable": None,
                    "runtimes": {"runc": {}},
                    "nodes": ["n1"],
                    "other": {"kept": 1},
                },
            )
        return Check(ok=True, message=str(os.getpid()))
"""

#: What the toy can do besides, for the tests that ask it to.
CAN = """
    async def sweep(self, config):
        log("sweep", config.name)

    async def discover(self, source="here"):
        return [ToyConfig(name="found", way=source)]

    async def address(self, address):
        if address == "nowhere":
            raise EnvUnavailable("that is no address")
        return ToyConfig(way=address)

    def unfenced(self, config):
        if config.way == "key":
            raise KeyError("zone")
        return {"none": True, "some": False, "one": 1}.get(config.way)

    async def exec(self, handle, argv, stdin, stdout, stderr):
        if argv == ["gone"]:
            raise EnvUnavailable(f"{handle} is gone")
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        read = b"".join([one async for one in stdin])
        out, err = await process.communicate(read)
        print("the driver prints")
        await stdout(out)
        await stderr(err)
        return process.returncode
"""

HERE: dict[str, Any] = {"name": "m"}


class Toy:
    """A toy driver's package, the processes that serve it, and what it wrote down."""

    def __init__(self, at: Path) -> None:
        self.at = at
        self.root = at / "toy"
        self.log = at / "toy.log"
        self.owners: list[Owner] = []

    def package(self, module: str = MODULE + CAN, **said: Any) -> None:
        package(self.root, "toy", module, **said)

    def owner(self, *, hello: bool = True, **said: Any) -> Owner:
        env = {"TOY_LOG": str(self.log), **said.pop("env", {})}
        log = self.at / f"stderr-{len(self.owners)}"
        owner = Owner(log, env=env, **said)
        self.owners.append(owner)
        if hello:
            owner.hello(self.root, "toy", "toy_driver:Driver")
        return owner

    def did(self, *what: str) -> list[list[Any]]:
        """What the toy wrote down, of those kinds, each without its kind if it is of one."""
        if not self.log.exists():
            return []
        said = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [one for one in said if not what or one[0] in what]


@pytest.fixture
def toy(tmp_path: Path) -> Iterator[Toy]:
    made = Toy(tmp_path)
    yield made
    for owner in made.owners:
        owner.kill()


@pytest.fixture
def owner(toy: Toy) -> Iterator[Owner]:
    toy.package()
    with toy.owner() as made:
        yield made


# -------------------------------------------------------------------------- what it is


def test_info_says_the_form_and_what_the_driver_can_do(toy: Toy, owner: Owner) -> None:
    assert toy.did() == []  # the hello loaded nothing

    said = owner.call("driver.info")

    assert said["id"] == "toy"
    fields = said["config_schema"]["properties"]
    assert list(fields) == ["name", "way", "token", "wait"]
    assert fields["name"]["readOnly"] is True
    assert (fields["way"]["label"], fields["way"]["order"]) == ("Way", 1)
    assert fields["token"]["secret"] is True
    assert "secret" not in fields["way"]
    assert said["capabilities"] == ["sweep", "discover", "address", "unfenced", "exec"]
    owner.call("driver.info")
    assert toy.did() == [["imported"], ["made"]]


def test_a_config_that_holds_itself_is_a_form_all_the_same(toy: Toy) -> None:
    toy.package(
        MODULE.replace(
            "    wait: float = 0.0\n",
            '    wait: float = 0.0\n    spare: "ToyConfig | None" = None\n',
        )
    )
    with toy.owner() as owner:
        said = owner.call("driver.info")["config_schema"]

    assert list(said["properties"]) == ["name", "way", "token", "wait", "spare"]
    assert "ToyConfig" in said["$defs"]


def test_a_driver_that_can_do_nothing_more_says_so_and_does_nothing(toy: Toy) -> None:
    toy.package(MODULE)
    with toy.owner() as owner:
        assert owner.call("driver.info")["capabilities"] == []
        assert owner.call("env.sweep", config=HERE) == {}
        assert owner.call("env.discover") == {"machines": []}
        assert owner.call("env.unfenced", config=HERE) == {"unfenced": None}
        assert owner.refused("env.address", address="far").kind == "EnvUnavailable"


def test_what_a_driver_can_do_is_asked_of_it(toy: Toy, owner: Owner) -> None:
    assert owner.call("env.sweep", config=HERE) == {}
    assert toy.did("sweep") == [["sweep", "m"]]
    machine = {"name": "found", "way": "here", "token": "", "wait": 0.0}
    assert owner.call("env.discover") == {"machines": [machine]}
    assert owner.call("env.discover", source="") == {"machines": [machine]}
    there = owner.call("env.discover", source="there")
    assert there == {"machines": [{**machine, "way": "there"}]}
    assert owner.call("env.address", address="far") == {
        **machine,
        "name": "",
        "way": "far",
    }
    refused = owner.refused("env.address", address="nowhere")
    assert (refused.kind, refused.message) == ("EnvUnavailable", "that is no address")


# --------------------------------------------------------------------------- opening


def test_a_sandbox_is_answered_as_the_driver_said_it(toy: Toy, owner: Owner) -> None:
    asked = request(
        workdir="~/x", cpu_count=2, needs=["ptrace"], labels={"a": "b"}, image=""
    )
    box = owner.call("env.open", config=HERE, request=asked)
    said = owner.call(
        "env.open", config={**HERE, "way": "said"}, request=request("two")
    )

    # What the driver leaves out of `resources` is left out, and is not 0.
    assert box == {
        "handle": "box-run-1-box",
        "target": "local",
        "workdir": "~/x",
        "managed": True,
    }
    assert said["resources"] == {"gpu_count": 0}
    assert toy.did("open")[0][1:] == [
        "run-1-box",
        "m",
        "~/x",
        2,
        ["ptrace"],
        {"a": "b"},
    ]


def test_a_request_names_its_machine(toy: Toy, owner: Owner) -> None:
    rng = random.Random()  # noqa: S311
    names: list[str] = []
    for at in range(100):
        names.append("".join(rng.choices("ab-_.é ", k=rng.randint(0, 9))))
        asked = request(f"box-{at}", machine=names[-1])
        owner.call("env.open", config={**HERE, "way": "unmanaged"}, request=asked)

    assert [one[2] for one in toy.did("open")] == names


@pytest.mark.parametrize("beside", [True, False], ids=["with it", "without it"])
def test_a_request_that_names_a_runtime_is_refused(
    toy: Toy, owner: Owner, beside: bool
) -> None:
    asked = request("box", machine="m")
    asked["runtime"] = "m" if beside else asked.pop("machine")
    said = {"config": HERE, "request": asked}
    refused = owner.asks_anyhow("env.open", said).refusal()

    assert refused.code == -32602
    assert "runtime" in refused.message
    assert toy.did("open") == []


def test_a_request_without_a_machine_is_refused(toy: Toy, owner: Owner) -> None:
    asked = request("box")
    del asked["machine"]
    said = {"config": HERE, "request": asked}
    refused = owner.asks_anyhow("env.open", said).refusal()

    assert refused.code == -32602
    assert "machine" in refused.message
    assert toy.did("open") == []


def test_calls_are_served_while_an_open_waits_and_progress_ends_with_it(
    owner: Owner,
) -> None:
    waiting = owner.asks("env.open", config={**HERE, "wait": 60}, request=request())
    until(lambda: waiting.progress == ["waiting"])

    assert owner.call("env.check", config=HERE)["ok"] is True
    told = owner.asks(
        "env.open", config={**HERE, "way": "tells"}, request=request("two")
    )
    told.answer()
    owner.call("env.check", config={**HERE, "wait": 0.2})

    assert told.progress == ["one", "two"]
    assert not waiting.answered.is_set()
    waiting.cancel()
    assert waiting.refusal().kind == "Cancelled"


def test_what_a_driver_prints_and_starts_is_kept_from_the_conversation(
    toy: Toy, owner: Owner
) -> None:
    owner.call("env.open", config={**HERE, "way": "print"}, request=request())

    assert toy.did("read") == [["read", 0]]
    until(lambda: "hello\n" in owner.log())
    assert "echoed\n" in owner.log()


def test_an_open_asked_again_answers_the_one_that_is_up(owner: Owner) -> None:
    box = owner.call("env.open", config=HERE, request=request())
    assert owner.call("env.open", config=HERE, request=request()) == box

    # Giving the second up is no reason to take down what the first answered.
    slow = {**HERE, "way": "stubborn", "wait": 60}
    for _ in range(20):
        again = owner.asks("env.open", config=slow, request=request())
        again.cancel()
        assert again.answered.wait(10)
    assert owner.call("env.open", config=HERE, request=request()) == box


def test_a_check_is_answered_as_the_contract_states_it(owner: Owner) -> None:
    said = owner.call("env.check", config={**HERE, "way": "details"})

    assert said["ok"] is False
    assert said["message"] == "short"
    assert said["resources"] == {
        "cpu_count": 2,
        "memory": 0,
        "gpu_count": 0,
        "gpu_memory": 0,
    }
    assert said["details"] == {
        "version": "27.1",
        "home": "['/', 'root']",
        "gpus": ["0", "1", "None"],
        "usable": None,
        "nodes": ["n1"],
        "other": {"kept": 1},
    }


# --------------------------------------------------------------------------- refusing

SANDBOX = {"handle": "h", "target": "local", "workdir": "/w"}


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("driver.prepare", {"more": 1}),
        ("driver.info", {"config": {"name": "m"}}),
        ("env.validate", {}),
        ("env.validate", {"config": "m"}),
        ("env.validate", {"config": {}}),
        ("env.validate", {"config": {"name": 1}}),
        ("env.validate", {"config": {"name": "m"}, "more": 1}),
        ("env.check", {"config": None}),
        ("env.sweep", {"config": []}),
        ("env.unfenced", {}),
        ("env.unfenced", {"config": {"way": "none"}}),
        ("env.discover", {"source": None}),
        ("env.discover", {"source": 1}),
        ("env.discover", {"from": ""}),
        ("env.address", {}),
        ("env.address", {"address": ""}),
        ("env.close", {}),
        ("env.close", {"sandbox": {"handle": "h", "target": "local"}}),
        ("env.close", {"sandbox": {**SANDBOX, "placement_harness": ""}}),
        ("env.close", {"sandbox": {**SANDBOX, "managed": 1}}),
        ("env.close", {"sandbox": {**SANDBOX, "path": ["there"]}}),
        ("env.close", {"sandbox": {**SANDBOX, "path": ["/a:/b"]}}),
        ("env.close", {"sandbox": {**SANDBOX, "resources": None}}),
        ("env.close", {"sandbox": {**SANDBOX, "resources": {"cpu_count": -1}}}),
        ("env.close", {"sandbox": {**SANDBOX, "resources": {"cpus": 1}}}),
        ("env.open", {"config": {"name": "m"}}),
        ("env.open", {"request": request()}),
        *(
            ("env.open", {"config": {"name": "m"}, "request": asked})
            for asked in (
                {"name": "a", "role": "", "workdir": "/w"},
                {"name": "a", "machine": "m", "workdir": "/w"},
                {"name": "a", "machine": "m", "role": ""},
                request(""),
                request(more=1),
                request(progress=None),
                request(machine=None),
                request(runtime=1),
                request(cpu_count=-1),
                request(cpu_count=1.5),
                request(cpu_count=True),
                request(cpu_count="1"),
                request(memory=None),
                request(image=None),
                request(needs=["root"]),
                request(needs=["ptrace", "ptrace"]),
                request(needs="ptrace"),
                request(labels={"a": 1}),
            )
        ),
    ],
)
def test_parameters_that_are_not_the_contracts_are_refused(
    toy: Toy, owner: Owner, method: str, params: dict[str, Any]
) -> None:
    refused = owner.asks_anyhow(method, params).refusal()

    assert (refused.code, refused.kind) == (-32602, "InvalidParams")
    assert owner.call("env.check", config=HERE)["ok"] is True
    assert toy.did("open", "close") == []


def test_a_number_that_is_whole_is_an_integer(toy: Toy, owner: Owner) -> None:
    owner.call("env.open", config=HERE, request=request(cpu_count=4.0))

    ((*_, cpus, _, _),) = toy.did("open")
    assert (cpus, type(cpus)) == (4, int)


@pytest.mark.parametrize("method", ["env.exec", "driver.close", "env.progress", ""])
def test_a_method_there_is_none_of_is_refused(owner: Owner, method: str) -> None:
    refused = owner.asks_anyhow(method, {}).refusal()

    assert (refused.code, refused.kind) == (-32601, "MethodNotFound")


def test_a_line_that_is_no_call_is_answered_and_the_next_served(owner: Owner) -> None:
    for line, kind in (
        (b"{", "ParseError"),
        (b"[" * 200_000, "ParseError"),
        (b"[]", "InvalidRequest"),
        (b"1", "InvalidRequest"),
        (b" " * (1 << 24), "TooLarge"),
    ):
        owner.says(line)
        assert owner.unnamed()["error"]["data"]["kind"] == kind
    assert owner.call("env.check", config=HERE)["ok"] is True


@pytest.mark.parametrize(
    ("way", "kind", "message"),
    [
        ("gone", "EnvConnectionError", "the wire is cut"),
        ("short", "ResourceUnmet", "no GPU is left"),
        ("unavailable", "EnvUnavailable", "no such place"),
        ("key", "EnvError", "KeyError: 'zone'"),
        ("timeout", "EnvError", "TimeoutError"),
        ("exit", "EnvError", "SystemExit: 3"),
        ("gives up", "EnvError", "the env driver toy gave the call up"),
    ],
)
def test_what_a_driver_raises_is_answered_by_its_kind(
    owner: Owner, way: str, kind: str, message: str
) -> None:
    refused = owner.refused("env.open", config={**HERE, "way": way}, request=request())

    assert (refused.kind, refused.message) == (kind, message)
    assert owner.call("env.check", config=HERE)["ok"] is True


def test_settings_the_config_refuses_reach_nothing(toy: Toy, owner: Owner) -> None:
    for config, why in (
        ({"name": "m", "way": "refused"}, "that is no way"),
        ({"name": "m", "colour": "red"}, "colour"),
    ):
        for method, more in (
            ("env.validate", {}),
            ("env.check", {}),
            ("env.sweep", {}),
            ("env.open", {"request": request()}),
        ):
            refused = owner.refused(method, config=config, **more)
            assert refused.kind == "EnvUnavailable"
            assert refused.message.startswith("the runtime m cannot be read: ")
            assert why in refused.message
        assert owner.call("env.unfenced", config=config) == {"unfenced": None}
    assert owner.call("env.validate", config=HERE) == {}
    assert toy.did("open", "sweep") == []


#: The toy, with a validator that exits or never returns.
MINDFUL = MODULE.replace(
    '        if value == "refused":\n',
    '        if value == "exits":\n            raise SystemExit(3)\n'
    '        if value == "waits":\n'
    '            log("waits")\n            time.sleep(3600)\n'
    '        if value == "refused":\n',
)

#: What reads a machine's settings, and what it takes besides them.
READING: list[tuple[str, dict[str, Any]]] = [
    ("env.validate", {}),
    ("env.check", {}),
    ("env.sweep", {}),
    ("env.open", {"request": request("waits")}),
]


@pytest.mark.parametrize(("method", "more"), READING)
def test_a_config_of_a_drivers_own_mind_holds_up_no_other_call(
    toy: Toy, method: str, more: dict[str, Any]
) -> None:
    toy.package(MINDFUL)
    with toy.owner() as owner:
        refused = owner.refused(method, config={**HERE, "way": "exits"}, **more)
        assert (refused.kind, refused.message) == ("EnvError", "SystemExit: 3")
        waiting = owner.asks(method, config={**HERE, "way": "waits"}, **more)
        until(lambda: toy.did("waits") != [])
        assert owner.asks("env.check", config=HERE).answer(10)["ok"] is True
        waiting.cancel()
        assert waiting.refusal(10).kind == "Cancelled"
    assert toy.did("open") == []


def test_the_end_of_input_waits_for_no_config_that_is_never_read(toy: Toy) -> None:
    toy.package(MINDFUL)
    with toy.owner() as owner:
        owner.call("env.open", config=HERE, request=request())
        for method, more in READING:
            owner.asks(method, config={**HERE, "way": "waits"}, **more)
        until(lambda: len(toy.did("waits")) > 0)
        owner.ends_input()
        assert owner.process.wait(20) == 0
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


@pytest.mark.parametrize(
    ("way", "said"),
    [("none", True), ("some", False), ("one", None), ("key", None), ("", None)],
)
def test_what_a_driver_says_of_fences(
    owner: Owner, way: str, said: bool | None
) -> None:
    answered = owner.call("env.unfenced", config={**HERE, "way": way})
    assert answered == {"unfenced": said}


# ------------------------------------------------------------------------- cancelling


def test_a_cancelled_open_is_answered_once_it_has_stopped(
    toy: Toy, owner: Owner
) -> None:
    slow = {**HERE, "way": "slow to stop", "wait": 60}
    opening = owner.asks("env.open", config=slow, request=request())
    until(lambda: opening.progress == ["waiting"])
    opening.cancel()

    refused = opening.refusal()

    assert (refused.code, refused.kind) == (-32800, "Cancelled")
    assert toy.did("cancelled", "stopped", "up") == [
        ["cancelled", "run-1-box"],
        ["stopped", "run-1-box"],
    ]
    opening.cancel()  # of a call that is answered: nothing
    assert owner.call("env.open", config=HERE, request=request())["managed"] is True


def test_a_sandbox_brought_up_regardless_is_closed_before_the_cancel_is_answered(
    toy: Toy, owner: Owner
) -> None:
    stubborn = {**HERE, "way": "stubborn", "wait": 60}
    opening = owner.asks("env.open", config=stubborn, request=request())
    until(lambda: opening.progress == ["waiting"])
    opening.cancel()

    assert opening.refusal().kind == "Cancelled"
    handle = "box-run-1-box"
    assert toy.did("up", "close", "closed") == [
        ["up", handle],
        ["close", handle],
        ["closed", handle],
    ]


def test_a_sandbox_that_closes_at_the_second_try_is_gone_once_the_cancel_is_answered(
    toy: Toy, owner: Owner
) -> None:
    stubborn = {**HERE, "way": "stubborn", "wait": 60}
    opening = owner.asks("env.open", config=stubborn, request=request("hard"))
    until(lambda: opening.progress == ["waiting"])
    opening.cancel()

    assert opening.refusal().kind == "Cancelled"
    assert toy.did("close", "closed") == [
        ["close", "box-hard"],
        ["close", "box-hard"],
        ["closed", "box-hard"],
    ]


#: Has a driver's process wait next to nothing from one try to take a sandbox down to the next.
HASTY = """
from hmz.drivers.envdriving import keeping

keeping._LATER = (0.01, 0.02, 0.03, 0.04)
"""


#: A driver whose sandboxes do not close before a test lets them.
CLINGING = MODULE.replace(
    '        log("close", sandbox.handle)\n',
    '        log("close", sandbox.handle)\n'
    "        if not os.path.exists(os.environ['TOY_LOG'] + '.lets'):\n"
    "            raise GoneError('the wire is cut')\n",
)


@pytest.mark.parametrize("ends", ["by itself", "end of input"])
def test_a_sandbox_still_up_after_a_cancel_is_closed_later(toy: Toy, ends: str) -> None:
    toy.package(CLINGING)
    with toy.owner() as owner:
        stubborn = {**HERE, "way": "stubborn", "wait": 60}
        opening = owner.asks("env.open", config=stubborn, request=request())
        until(lambda: opening.progress == ["waiting"])
        opening.cancel()

        refused = opening.refusal()

        assert (refused.code, refused.kind) == (-32800, "Cancelled")
        assert "the sandbox box-run-1-box is still up" in owner.log()
        assert "the wire is cut" in owner.log()
        toy.log.with_name("toy.log.lets").touch()
        if ends == "by itself":
            until(lambda: toy.did("closed") != [], 20)
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


def test_a_sandbox_still_up_that_is_opened_again_is_its_callers(toy: Toy) -> None:
    """What nobody was told of is another's once it is answered."""
    toy.package(CLINGING)
    with toy.owner() as owner:
        stubborn = {**HERE, "way": "stubborn", "wait": 60}
        opening = owner.asks("env.open", config=stubborn, request=request())
        until(lambda: opening.progress == ["waiting"])
        opening.cancel()
        assert opening.refusal().kind == "Cancelled"

        box = owner.call("env.open", config=HERE, request=request())
        toy.log.with_name("toy.log.lets").touch()

        assert box["handle"] == "box-run-1-box"
        threading.Event().wait(2)  # Longer than until it would be tried again.
        assert toy.did("closed") == []
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


@pytest.mark.parametrize("ends", ["answer", "cancel"])
def test_a_sandbox_that_is_refused_and_does_not_close_is_closed_later(
    toy: Toy, ends: str
) -> None:
    toy.package(CLINGING)
    with toy.owner() as owner:
        config = {**HERE, "way": "no exec"}
        opening = owner.asks("env.open", config=config, request=request())
        until(lambda: toy.did("close") != [])
        if ends == "cancel":
            opening.cancel()
        refused = opening.refusal()
        assert refused.kind == ("Cancelled" if ends == "cancel" else "EnvError")
        assert "the sandbox box-run-1-box is still up" in owner.log()
        toy.log.with_name("toy.log.lets").touch()
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


def test_a_cancelled_check_is_answered(owner: Owner) -> None:
    checking = owner.asks("env.check", config={**HERE, "wait": 60})
    checking.cancel()

    assert checking.refusal().kind == "Cancelled"


def test_every_call_is_answered_once_however_calls_and_cancels_cross(
    toy: Toy, owner: Owner
) -> None:
    """150 trials."""
    seed = random.randrange(1 << 32)  # noqa: S311
    rng = random.Random(seed)  # noqa: S311
    ways = ("", "stubborn", "slow to stop", "tells", "gone", "key", "gives up")
    up: dict[str, dict[str, Any]] = {}
    for trial in range(150):
        asked: list[Asked] = []
        for at in range(rng.randint(1, 6)):
            wait = rng.choice((0.0, 0.0005, 0.002, 0.01))
            config = {**HERE, "way": rng.choice(ways), "wait": wait}
            if config["way"] == "slow to stop":
                config["wait"] = 0.002 if trial % 10 else 60
            what = rng.choice(("env.open", "env.open", "env.check", "env.unfenced"))
            more = {"request": request(f"t{trial}-{at}")} if what == "env.open" else {}
            asked.append(owner.asks(what, config=config, **more))
            if rng.random() < 0.5:
                threading.Event().wait(rng.choice((0, 0.0005, 0.002, 0.01)))
                rng.choice(asked).cancel()
        for one in asked:
            if not one.answered.wait(0.05):
                one.cancel()
        for one in asked:
            assert one.answered.wait(20), f"seed {seed}, trial {trial}: {one.method}"
            if one.method == "env.open" and "result" in one.said:
                box = one.said["result"]
                up[box["handle"]] = box
        assert owner.faults == [], f"seed {seed}, trial {trial}"

    # Nothing is up but what was answered.
    did = toy.did("up", "closed")
    left = {one[1] for one in did if one[0] == "up"}
    left -= {one[1] for one in did if one[0] == "closed"}
    assert left == up.keys(), f"seed {seed}"
    for box in up.values():
        owner.call("env.close", sandbox=box)


# ------------------------------------------------------------------ closing, and the end


def test_what_was_opened_is_closed_as_it_was_answered(toy: Toy, owner: Owner) -> None:
    box = owner.call("env.open", config=HERE, request=request("hard"))

    assert owner.refused("env.close", sandbox=box).kind == "EnvConnectionError"
    assert owner.call("env.close", sandbox=box) == {}
    assert owner.call("env.close", sandbox=box) == {}
    # One an earlier process of the driver opened.
    assert owner.call("env.close", sandbox={**box, "handle": "box-older"}) == {}

    assert [one[1] for one in toy.did("closed")] == [
        "box-hard",
        "box-hard",
        "box-older",
    ]


def _lets(toy: Toy) -> None:
    """Has the platform of :data:`CLINGING` take sandboxes down from now on."""
    toy.log.with_name("toy.log.lets").touch()


@pytest.mark.parametrize("opens", [1, 2])
def test_a_sandbox_whose_close_is_refused_goes_without_another_call(
    toy: Toy, opens: int
) -> None:
    """However many opens answered it: whoever closed it is told why, and asks no more."""
    toy.package(HASTY + CLINGING)
    with toy.owner() as owner:
        boxes = [
            owner.call("env.open", config=HERE, request=request()) for _ in range(opens)
        ]
        refused = owner.refused("env.close", sandbox=boxes[-1])
        assert (refused.kind, refused.message) == (
            "EnvConnectionError",
            "the wire is cut",
        )
        assert "the sandbox box-run-1-box is still up" in owner.log()
        until(lambda: len(toy.did("close")) > 5)
        assert toy.did("closed") == []
        _lets(toy)
        until(lambda: toy.did("closed") != [])
        until(lambda: "is not kept up any longer" in owner.log())
        tries = len(toy.did("close"))
        threading.Event().wait(0.3)  # Longer than until it would be tried again.
        assert len(toy.did("close")) == tries
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


def test_a_sandbox_refused_time_and_again_is_tried_by_one(toy: Toy) -> None:
    """Asking again meanwhile has it tried then, and no more often from then on."""
    told = CLINGING.replace(
        "            raise GoneError",
        "            log('refused', sandbox.handle)\n            raise GoneError",
    )
    assert told != CLINGING
    toy.package(HASTY.replace("0.04)", "0.5)") + told)
    with toy.owner() as owner:
        box = owner.call("env.open", config=HERE, request=request())
        for _ in range(20):
            owner.refused("env.close", sandbox=box)
        threading.Event().wait(0.3)  # Longer than all the pauses but the last.
        tries = len(toy.did("close"))
        threading.Event().wait(1.75)
        assert 1 <= len(toy.did("close")) - tries <= 4
        # Right after one refused, and so half a second before the next: a try between the two
        # lines below would take it down before its owner does.
        refused = len(toy.did("refused"))
        until(lambda: len(toy.did("refused")) > refused)
        _lets(toy)
        assert owner.call("env.close", sandbox=box) == {}
        threading.Event().wait(1)
        assert toy.did("closed") == [["closed", "box-run-1-box"]]


def test_a_sandbox_refused_as_it_was_closed_is_whose_opens_it_again(toy: Toy) -> None:
    toy.package(HASTY + CLINGING)
    with toy.owner() as owner:
        box = owner.call("env.open", config=HERE, request=request())
        owner.refused("env.close", sandbox=box)
        assert owner.call("env.open", config=HERE, request=request()) == box
        # A try under way as it was opened is over by now.
        threading.Event().wait(0.1)
        tries = len(toy.did("close"))
        _lets(toy)
        threading.Event().wait(0.3)
        assert len(toy.did("close")) == tries
        assert toy.did("closed") == []
        assert owner.call("env.close", sandbox=box) == {}
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


@pytest.mark.parametrize("relents", [True, False])
def test_a_sandbox_refused_as_it_was_closed_is_closed_at_the_end_of_input(
    toy: Toy, relents: bool
) -> None:
    toy.package(CLINGING if relents else HASTY + CLINGING)
    with toy.owner() as owner:
        box = owner.call("env.open", config=HERE, request=request())
        owner.refused("env.close", sandbox=box)
        if relents:
            _lets(toy)
        owner.ends_input()
        assert owner.process.wait(30) == 0

    assert toy.did("closed") == ([["closed", "box-run-1-box"]] if relents else [])
    assert ("the sandbox box-run-1-box is not closed" in owner.log()) is not relents
    assert "was destroyed" not in owner.log()


def test_a_machine_nobody_brought_up_is_never_taken_down(toy: Toy) -> None:
    toy.package()
    with toy.owner() as owner:
        found = {**HERE, "way": "unmanaged"}
        box = owner.call("env.open", config=found, request=request())
        assert box["managed"] is False
        assert owner.call("env.close", sandbox=box) == {}
        owner.call("env.open", config=found, request=request("two"))

    assert toy.did("close") == []


def test_the_end_of_input_gives_up_what_runs_and_closes_what_is_up(toy: Toy) -> None:
    toy.package()
    with toy.owner() as owner:
        boxes = [
            owner.call("env.open", config=HERE, request=request(name))
            for name in ("one", "two", "hard")
        ]
        owner.call("env.close", sandbox=boxes[0])
        for way, name in (
            ("", "three"),
            ("stubborn", "four"),
            ("slow to stop", "five"),
        ):
            waiting = owner.asks(
                "env.open",
                config={**HERE, "way": way, "wait": 60},
                request=request(name),
            )
            until(lambda one=waiting: one.progress == ["waiting"])
        owner.ends_input()
        assert owner.process.wait(30) == 0

    assert sorted(one[1] for one in toy.did("cancelled")) == ["five", "four", "three"]
    closed = sorted(one[1] for one in toy.did("closed"))
    assert closed == ["box-four", "box-hard", "box-one", "box-two"]


#: A driver whose `one` does not close while another open of its name goes on, which goes on
#: until that was refused three times. Its `two` is closed only after that open is over.
HOLDING = MODULE.replace(
    "        if req.name in self.open_:\n",
    """        if config.way == "again":
            self.refused = 0
            req.progress("waiting")
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                while self.refused < 3:
                    await asyncio.sleep(0.01)
                self.refused = None
                log("cancelled", req.name)
                raise
        if req.name in self.open_:
""",
).replace(
    '        log("close", sandbox.handle)\n',
    """        log("close", sandbox.handle)
        if sandbox.handle == "box-one" and self.refused is not None:
            self.refused += 1
            raise GoneError("its name is held")
        while self.refused is not None:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.5)
""",
)


def test_a_sandbox_whose_name_an_open_held_at_the_end_of_input_is_closed_after_it(
    toy: Toy,
) -> None:
    toy.package(HOLDING)
    with toy.owner() as owner:
        for name in ("one", "two"):
            owner.call("env.open", config=HERE, request=request(name))
        again = {**HERE, "way": "again"}
        opening = owner.asks("env.open", config=again, request=request("one"))
        until(lambda: opening.progress == ["waiting"])
        owner.ends_input()
        assert owner.process.wait(30) == 0

    assert toy.did("cancelled", "closed") == [
        ["cancelled", "one"],
        ["closed", "box-two"],
        ["closed", "box-one"],
    ]


def test_a_sandbox_that_is_refused_for_long_is_closed_at_the_end_of_input(
    toy: Toy,
) -> None:
    """It is tried again after each of the pauses there are."""
    toy.package(
        HASTY
        + MODULE.replace(
            "        self.closing += 1\n",
            """        self.closing += 1
        if self.closing < 7:
            raise GoneError("the wire is cut")
""",
        )
    )
    with toy.owner() as owner:
        owner.call("env.open", config=HERE, request=request())
    assert toy.did("closed") == [["closed", "box-run-1-box"]]
    assert "the sandbox box-run-1-box is still up" in owner.log()
    assert "is not closed" not in owner.log()


@pytest.mark.parametrize("raised", ["SystemExit(1)", "asyncio.CancelledError()"])
def test_a_sandbox_that_will_not_close_keeps_no_other_up(toy: Toy, raised: str) -> None:
    closing = '        log("close", sandbox.handle)\n'
    toy.package(
        HASTY
        + MODULE.replace(
            closing,
            f'{closing}        if sandbox.handle == "box-bad":\n'
            f"            raise {raised}\n",
        )
    )
    with toy.owner() as owner:
        for name in ("bad", "good"):
            owner.call("env.open", config=HERE, request=request(name))
        stubborn = {**HERE, "way": "no exec"}
        refused = owner.refused("env.open", config=stubborn, request=request("bad2"))
        assert refused.kind == "EnvError"
        box = owner.call("env.open", config=HERE, request=request("bad"))
        assert owner.refused("env.close", sandbox=box).kind == "EnvError"
        assert owner.call("env.check", config=HERE)["ok"] is True

    assert ["closed", "box-good"] in toy.did("closed")
    assert "the sandbox box-bad is not closed" in owner.log()


#: A driver served by a process that waits next to nothing for calls that do not stop. Its
#: closing, or its opening past a cancel, takes much longer.
SLOW = """
from hmz.drivers.envdriving import serving

serving._SOON = 0.05
serving._LATE = 0.1
""" + MODULE.replace(
    '                if config.way != "stubborn":\n',
    "                await asyncio.sleep(2)\n"
    '                if config.way != "stubborn":\n',
).replace(
    '        log("close", sandbox.handle)\n',
    """        log("close", sandbox.handle)
        if sandbox.handle == "box-slow":
            await asyncio.sleep(2)
        if sandbox.handle == "box-refused" and self.closing == 0:
            self.closing += 1
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(2)
                raise GoneError("not now") from None
""",
)


@pytest.mark.parametrize("what", ["slow", "stubborn", "refused"])
def test_the_end_of_input_takes_as_long_as_a_sandbox_takes_to_go(
    toy: Toy, what: str
) -> None:
    """Each is closed before the process ends.

    One is long in going, one comes up late, and the closing of one was given up and fails late.
    """
    toy.package(SLOW)
    with toy.owner() as owner:
        if what == "stubborn":
            config = {**HERE, "way": "stubborn", "wait": 60}
            opening = owner.asks("env.open", config=config, request=request(what))
            until(lambda: opening.progress == ["waiting"])
        else:
            box = owner.call("env.open", config=HERE, request=request(what))
            if what == "refused":
                owner.asks("env.close", sandbox=box)
                until(lambda: toy.did("close") != [])
    assert toy.did("closed") == [["closed", f"box-{what}"]]


@pytest.mark.parametrize("gone", ["before the end", "at the end"])
def test_a_sandbox_is_closed_though_nobody_reads_what_is_printed(
    toy: Toy, gone: str
) -> None:
    """Whoever read it may have been killed with the owner."""
    toy.package(
        MODULE.replace(
            '        log("closed", sandbox.handle)\n',
            '        print("one")\n'
            '        print("two", file=sys.stderr, flush=True)\n'
            '        subprocess.run(["sh", "-c", "echo three && echo four >&2"], check=True)\n'
            '        log("closed", sandbox.handle)\n',
        )
    )
    reads, writes = os.pipe()
    with toy.owner(prints_to=writes) as owner:
        os.close(writes)
        box, _ = (
            owner.call("env.open", config=HERE, request=request(name))
            for name in ("one", "two")
        )
        if gone == "before the end":
            os.close(reads)
        owner.call("env.close", sandbox=box)
        if gone == "at the end":
            assert os.read(reads, 1 << 16) != b""
            os.close(reads)
    assert toy.did("closed") == [["closed", "box-one"], ["closed", "box-two"]]


def test_the_end_of_input_waits_for_no_driver_that_never_loads(toy: Toy) -> None:
    toy.package(MODULE + "\ntime.sleep(3600)\n")
    with toy.owner() as owner:
        info = owner.asks("driver.info")
        until(lambda: toy.did("imported") != [])
        assert owner.call("env.unfenced", config=HERE) == {"unfenced": None}
        info.cancel()
        assert info.refusal().kind == "Cancelled"
        owner.asks("env.check", config=HERE)
        owner.ends_input()
        assert owner.process.wait(20) == 0


# ---------------------------------------------------------------------------- loading


@pytest.mark.parametrize(
    ("module", "why"),
    [
        ("import no_such_module\n", "No module named 'no_such_module'"),
        ("raise SystemExit(4)\n", "SystemExit: 4"),
        ("exec('def (')\n", "SyntaxError"),
        ("class Driver:\n    pass\n", "is no env driver"),
        ("", "has no attribute 'Driver'"),
        (
            MODULE.replace('log("made")', "raise RuntimeError('not today')"),
            "cannot be made: RuntimeError: not today",
        ),
    ],
)
def test_a_package_that_will_not_load_is_unavailable_till_it_is_changed(
    toy: Toy, module: str, why: str
) -> None:
    toy.package(
        f"open(__import__('os').environ['TOY_LOG'], 'a').write('1\\n')\n{module}"
    )
    with toy.owner() as owner:
        for _ in range(2):
            for refused in (
                owner.refused("driver.info"),
                owner.refused("env.open", config=HERE, request=request()),
            ):
                assert refused.kind == "EnvUnavailable"
                begins = "the env driver toy cannot be loaded: "
                assert refused.message.startswith(begins)
                assert why in refused.message
        assert owner.call("env.unfenced", config=HERE) == {"unfenced": None}
        assert toy.log.read_text().splitlines()[0] == "1"
        assert toy.log.read_text().count("1\n") == 1

        toy.log.unlink()
        toy.package()
        os.utime(toy.root / "hmz.toml", ns=(1, 1))
        assert owner.call("driver.info")["id"] == "toy"


def test_a_manifest_that_cannot_be_used_is_unavailable(toy: Toy) -> None:
    toy.package()
    manifest = toy.root / "hmz.toml"
    good = manifest.read_text()
    with toy.owner() as owner:
        for text, why in (
            (good.replace('"toy_driver:Driver"', '"toy_driver"'), "object"),
            (good.replace("[driver]", 'requires-python = "<3"\n[driver]'), "<3"),
            (good.replace('id = "toy"', 'id = "boy"'), "boy"),
        ):
            manifest.write_text(text)
            for refused in (
                owner.refused("driver.info"),
                owner.refused("driver.prepare"),
            ):
                assert refused.kind == "EnvUnavailable"
                assert why in refused.message
        assert toy.did() == []
        manifest.write_text(good)
        assert owner.call("driver.info")["id"] == "toy"
        # Loaded once: what becomes of the package then is nothing to it.
        manifest.unlink()
        assert owner.call("env.check", config=HERE)["ok"] is True


UV = """#!{python}
import json, os, pathlib, sys, time
args = sys.argv[1:]
pathlib.Path(os.environ["UV_LOG"]).open("a").write(json.dumps([os.getpid(), *args]) + "\\n")
at = pathlib.Path(args[args.index("--target") + 1])
at.mkdir(parents=True)
if told := os.environ.get("UV_TOLD"):
    pathlib.Path(told).write_text(json.dumps(dict(os.environ)))
if os.environ.get("UV_FAILS"):
    sys.exit("error: no such package")
if os.environ.get("UV_WAITS") == "alone":
    time.sleep(3600)
if os.environ.get("UV_WAITS"):
    # As uv does while it builds: a process of its own, whose end it waits for.
    if (child := os.fork()) == 0:
        pathlib.Path(os.environ["UV_LOG"]).open("a").write(json.dumps([os.getpid()]) + "\\n")
        time.sleep(3600)
    os.waitpid(child, 0)
(at / "toy_needs.py").write_text("SAID = 'installed'\\n")
"""


#: Has a driver's process find no `pip`, which the Python of a test may have.
NO_PIP = """
import importlib.util as util
finds = util.find_spec
util.find_spec = lambda name, *more: None if name == "pip" else finds(name, *more)
"""


class Uv:
    """A `uv` that installs a module, alone on `PATH`."""

    def __init__(self, at: Path) -> None:
        self.bin = at / "uv-bin"
        self.bin.mkdir()
        self.log = at / "uv.log"
        self.cache = at / "cache"
        (self.bin / "uv").write_text(UV.format(python=sys.executable))
        (self.bin / "uv").chmod(0o755)
        self.env = {
            "PATH": str(self.bin),
            "UV_LOG": str(self.log),
            "XDG_CACHE_HOME": str(self.cache),
        }

    def is_pip(self) -> dict[str, Any]:
        """What an owner is made with whose Python has a `pip` that does the same, and no `uv`."""
        python = self.bin.parent / "python"
        python.mkdir()
        (self.bin / "uv").rename(python / "python")
        # Of the Python of a test, which may have none.
        (python / "pip.py").touch()
        return {
            "env": self.env,
            "before": f"import sys; sys.path.insert(0, {str(python)!r}); "
            f"sys.executable = {str(python / 'python')!r}",
        }

    def runs(self) -> list[list[Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def left(self) -> list[str]:
        at = self.cache / "hmz" / "envdrivers" / "toy"
        return sorted(one.name for one in at.glob("*")) if at.exists() else []


@pytest.fixture
def uv(tmp_path: Path) -> Uv:
    return Uv(tmp_path)


NEEDY = "import toy_needs\n" + MODULE + CAN


def test_what_a_driver_depends_on_is_installed_and_nothing_imported(
    toy: Toy, uv: Uv
) -> None:
    toy.package(NEEDY, dependencies=["toy-needs>=1.5"])
    said = {
        "dependencies": ["toy-needs>=1.5"],
        "implementation": sys.implementation.name,
        "platform": f"{sys.platform}-{platform.machine()}",
        "python": "{}.{}".format(*sys.version_info[:2]),
    }
    digest = hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()[:16]
    with toy.owner(env=uv.env) as owner:
        fenced = {"config": {**HERE, "way": "none"}}
        assert owner.call("env.unfenced", **fenced) == {"unfenced": None}
        assert uv.runs() == []

        assert owner.call("driver.prepare") == {}

        assert uv.left() == [digest]
        site = uv.cache / "hmz" / "envdrivers" / "toy" / digest / "site"
        assert (site / "toy_needs.py").is_file()
        assert toy.did() == []
        assert owner.call("driver.prepare") == {}
        assert owner.call("env.unfenced", **fenced) == {"unfenced": True}
        assert len(uv.runs()) == 1
        assert uv.runs()[0][1:3] == ["pip", "install"]
        assert uv.runs()[0][-1] == "toy-needs>=1.5"


def test_a_driver_is_prepared_as_it_is_first_asked(toy: Toy, uv: Uv) -> None:
    toy.package(NEEDY, dependencies=["toy-needs"])
    with toy.owner(env=uv.env) as owner:
        asked = [owner.asks("env.check", config=HERE) for _ in range(5)]
        assert all(one.answer()["ok"] for one in asked)

    assert len(uv.runs()) == 1
    assert toy.did() == [["imported"], ["made"]]


def test_what_cannot_be_installed_is_unavailable(toy: Toy, uv: Uv) -> None:
    toy.package(NEEDY, dependencies=["toy-needs"])
    with toy.owner(env={**uv.env, "PATH": "/nowhere"}, before=NO_PIP) as owner:
        refused = owner.refused("driver.prepare")
        assert refused.kind == "EnvUnavailable"
        assert "uv, which is not on PATH, or pip, which" in refused.message
        assert owner.refused("driver.info").message.startswith(
            "the env driver toy cannot be loaded: toy depends on toy-needs"
        )
        assert owner.call("env.unfenced", config=HERE) == {"unfenced": None}
        assert uv.left() == []
    with toy.owner(env={**uv.env, "UV_FAILS": "1"}) as owner:
        refused = owner.refused("driver.prepare")
        assert refused.kind == "EnvUnavailable"
        assert "error: no such package" in refused.message
        assert uv.left() == []
    assert toy.did() == []


def test_where_there_is_no_uv_the_pip_of_this_python_installs(toy: Toy, uv: Uv) -> None:
    """Where uv is missing."""
    toy.package(NEEDY, dependencies=["toy-needs>=1.5"])
    pip = uv.is_pip()
    with toy.owner(env={**pip["env"], "UV_FAILS": "1"}, before=pip["before"]) as owner:
        refused = owner.refused("driver.prepare")
        assert refused.kind == "EnvUnavailable"
        assert refused.message == (
            "pip could not install what toy depends on: error: no such package"
        )
        assert uv.left() == []
    with toy.owner(**pip) as owner:
        assert owner.call("driver.prepare") == {}
        (digest,) = uv.left()
        site = uv.cache / "hmz" / "envdrivers" / "toy" / digest / "site"
        assert (site / "toy_needs.py").is_file()
        assert toy.did() == []
        assert owner.call("env.check", config=HERE)["ok"] is True
    (_, *failed), (_, *asked) = uv.runs()
    # `-E`: that `pip`, and none that a `PYTHONPATH` or the directory it is started in has.
    assert failed[:3] == asked[:3] == ["-EPm", "pip", "install"]
    assert "--no-cache-dir" in asked
    # Nothing is compiled beside what a driver depends on.
    assert "--no-compile" in asked
    # No option its user set for every install has it go elsewhere.
    assert {"--no-user", "--root=/", "--prefix="} <= set(asked)
    assert asked[-3] == "--target"
    assert asked[-1] == "toy-needs>=1.5"


def test_where_there_is_uv_no_pip_mends_what_it_fails_at(toy: Toy, uv: Uv) -> None:
    toy.package(NEEDY, dependencies=["toy-needs"])
    at = uv.bin.parent / "python"
    at.mkdir()
    (at / "pip.py").write_text("raise SystemExit('asked')\n")
    before = f"import sys; sys.path.insert(0, {str(at)!r})"
    with toy.owner(env={**uv.env, "UV_FAILS": "1"}, before=before) as owner:
        said = owner.refused("driver.prepare").message
    assert said == "uv could not install what toy depends on: error: no such package"


def test_what_its_author_named_is_fetched_by_no_sign_in_for_any_host(
    toy: Toy, uv: Uv, tmp_path: Path
) -> None:
    """REQ-DAEMON-053: also as a driver is first asked."""
    toy.package(
        NEEDY, dependencies=["toy-needs @ git+https://elsewhere.example/toy-needs"]
    )
    withheld = {
        "GIT_ASKPASS": "/of/askpass",
        "SSH_ASKPASS": "",
        "GH_TOKEN": "of-github",
        "GIT_CONFIG_COUNT": "",
        "GIT_CONFIG_PARAMETERS": "'http.extraheader'='X-Token: token'",
        "DISPLAY": ":0",
    }
    told = tmp_path / "told"
    given = {**uv.env, **withheld, "UV_TOLD": str(told), "GIT_SSL_CAINFO": "/of/ca"}
    with toy.owner(env={**given, "UV_FAILS": "1"}) as owner:
        said = owner.refused("driver.prepare").message
        assert said.endswith(
            "error: no such package; as somebody else than you named it, git was not "
            "given GIT_ASKPASS, GH_TOKEN and GIT_CONFIG_PARAMETERS: a sign-in for it "
            "takes a credential helper set up for its host"
        )
    with toy.owner(env=given) as owner:
        assert owner.call("env.check", config=HERE)["ok"] is True
    was = json.loads(told.read_text())
    assert not (withheld.keys() - {"GIT_CONFIG_COUNT", "GIT_ASKPASS"}) & was.keys()
    # Which a git that takes no setting by a variable knows as well.
    assert was["GIT_ASKPASS"] == ""
    assert was["GIT_SSL_CAINFO"] == "/of/ca"
    settings = {name: was[name] for name in was if name.startswith("GIT_CONFIG_")}
    assert settings == {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.askPass",
        "GIT_CONFIG_VALUE_0": "",
    }


def test_no_sign_in_is_told_of_where_no_repository_is_named(toy: Toy, uv: Uv) -> None:
    """REQ-DAEMON-053."""
    toy.package(NEEDY, dependencies=["toy-needs"])
    given = {**uv.env, "GIT_ASKPASS": "/of/askpass", "UV_FAILS": "1"}
    with toy.owner(env=given) as owner:
        said = owner.refused("driver.prepare").message
        assert said.endswith("error: no such package")


def test_a_dependency_that_names_a_variable_is_refused_till_it_is_there(
    toy: Toy, uv: Uv
) -> None:
    """One that is installed already."""
    one = "toy-needs @ https://elsewhere.example/${HOME}/toy_needs-1-py3-none-any.whl"
    toy.package(NEEDY, dependencies=[one])
    with toy.owner(env=uv.env) as owner:
        for method, given in (("driver.prepare", {}), ("env.check", {"config": HERE})):
            said = owner.refused(method, **given).message
            assert f"{one!r} may name no variable of the environment" in said
        assert uv.runs() == []
        assert uv.left() == []

    # As an earlier release left it.
    digest = hashlib.sha256(
        json.dumps(
            {
                "dependencies": [one],
                "implementation": sys.implementation.name,
                "platform": f"{sys.platform}-{platform.machine()}",
                "python": "{}.{}".format(*sys.version_info[:2]),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()[:16]
    site = uv.cache / "hmz" / "envdrivers" / "toy" / digest / "site"
    site.mkdir(parents=True)
    (site / "toy_needs.py").write_text("SAID = 'installed'\n")
    with toy.owner(env=uv.env) as owner:
        assert owner.call("env.check", config=HERE)["ok"] is True
    assert uv.runs() == []


def test_what_signs_the_url_of_a_dependency_is_not_shown(toy: Toy, uv: Uv) -> None:
    toy.package(
        NEEDY,
        dependencies=[
            "toy-needs @ https://me:hunter@elsewhere.example/toy_needs-1-py3-none-any.whl"
        ],
    )
    with toy.owner(env={**uv.env, "PATH": "/nowhere"}, before=NO_PIP) as owner:
        said = owner.refused("driver.prepare").message
    assert "toy-needs @ https://***@elsewhere.example/" in said
    assert "hunter" not in said


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_an_install_given_up_leaves_nothing(toy: Toy, uv: Uv, ends: str) -> None:
    toy.package(NEEDY, dependencies=["toy-needs"])
    with toy.owner(env={**uv.env, "UV_WAITS": "1"}) as owner:
        first = owner.asks("driver.prepare")
        second = owner.asks("env.check", config=HERE)
        until(lambda: len(uv.runs()) == 2)
        # A group of their own, which is ended whole and holds nothing else.
        (leader, *_), (child,) = uv.runs()
        assert (os.getpgid(leader), os.getpgid(child)) == (leader, leader)
        assert owner.call("env.unfenced", config=HERE) == {"unfenced": None}
        if ends == "cancel":
            first.cancel()
            assert first.refusal().kind == "Cancelled"
            # The other still waits for it.
            assert all(lives(one[0]) for one in uv.runs())
            second.cancel()
            assert second.refusal().kind == "Cancelled"
        else:
            owner.ends_input()
            assert owner.process.wait(20) == 0
        until(lambda: not any(lives(one[0]) for one in uv.runs()), 5)
        assert uv.left() == []


@pytest.mark.skipif(sys.platform != "linux", reason="Linux ends it with its parent")
def test_an_install_ends_with_a_process_that_is_killed(toy: Toy, uv: Uv) -> None:
    toy.package(NEEDY, dependencies=["toy-needs"])
    owner = toy.owner(env={**uv.env, "UV_WAITS": "alone"})
    owner.asks("driver.prepare")
    until(lambda: len(uv.runs()) == 1)
    ((leader, *_),) = uv.runs()
    until(lambda: uv.left() != [])

    owner.kill()

    try:
        until(lambda: not lives(leader), 5)
    finally:
        if lives(leader):
            os.kill(leader, signal.SIGKILL)
    # What it leaves is nothing the next one takes for whole.
    (half,) = uv.left()
    with toy.owner(env=uv.env) as other:
        assert other.call("env.check", config=HERE)["ok"] is True
        assert len(uv.runs()) == 2
        (whole,) = set(uv.left()) - {half}
        assert whole in half


# ------------------------------------------------------------------ owners, and the bridge


def test_sandboxes_are_the_owners_and_not_this_processs(toy: Toy) -> None:
    toy.package()
    gone = subprocess.Popen(["true"])
    gone.wait()
    for pid, stale in ((os.getpid(), False), (gone.pid, True)):
        with toy.owner(pid=pid) as owner:
            said = owner.call("env.check", config={**HERE, "way": "labels"})["details"]
            assert said["humanize.pid"] == str(pid)
            assert said["stale"] is stale


def _bridged(box: dict[str, Any], argv: list[str], read: bytes) -> Any:
    line = Road.to(Target.parse(box["target"])).line(argv)
    return subprocess.run(
        line, input=read, capture_output=True, timeout=60, check=False
    )


def test_a_machine_only_its_driver_reaches_is_reached_through_the_bridge(
    toy: Toy, owner: Owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TOY_LOG", str(toy.log))
    box = owner.call("env.open", config={**HERE, "way": "exec"}, request=request())
    assert box["target"].startswith("exec://")

    ran = _bridged(box, ["/bin/sh", "-c", "cat; echo no >&2; exit 7"], b"\0one\xff")
    assert (ran.returncode, ran.stdout) == (7, b"\0one\xff")
    assert ran.stderr == b"no\nthe driver prints\n"

    gone = _bridged(box, ["gone"], b"")
    assert (gone.returncode, gone.stdout) == (125, b"")
    assert b"box-run-1-box is gone" in gone.stderr
    broken = toy.root / "toy_driver.py"
    broken.write_text("raise RuntimeError('not today')\n")
    ran = _bridged(box, ["true"], b"")
    assert ran.returncode == 125
    assert b"not today" in ran.stderr

    assert owner.call("env.close", sandbox=box) == {}
    assert toy.did("closed") == [["closed", "box-run-1-box"]]


def test_a_driver_that_runs_no_commands_answers_no_exec_target(toy: Toy) -> None:
    toy.package(MODULE)
    with toy.owner() as owner:
        refused = owner.refused(
            "env.open", config={**HERE, "way": "no exec"}, request=request()
        )
        assert refused.kind == "EnvError"
        assert "has no exec" in refused.message
        # What it brought up is taken down, there being no way to reach it.
        until(lambda: toy.did("closed") == [["closed", "box-run-1-box"]])


def test_many_calls_wait_side_by_side(owner: Owner) -> None:
    began = [
        owner.asks("env.open", config={**HERE, "wait": 60}, request=request(f"b-{at}"))
        for at in range(100)
    ]
    until(lambda: all(one.progress for one in began))

    assert owner.call("env.check", config=HERE)["ok"] is True
    for one in began:
        one.cancel()
    assert {one.refusal().kind for one in began} == {"Cancelled"}
