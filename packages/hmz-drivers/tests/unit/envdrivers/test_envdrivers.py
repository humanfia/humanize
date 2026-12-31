"""`hmz.envdrivers`: the interface a driver implements, and what crosses the pipe to it."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import TYPE_CHECKING

import pydantic
import pytest

from hmz.envdrivers import (
    NEEDS,
    CanDiscover,
    CanExec,
    CanSweep,
    Check,
    Config,
    EnvConnectionError,
    EnvDriver,
    EnvError,
    EnvUnavailable,
    OpenRequest,
    Resources,
    ResourceUnmet,
    Sandbox,
    hints,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, Sequence

    from hmz.envdrivers import Sink


class _Box(Config):
    host: str = pydantic.Field(json_schema_extra=hints(label="Host", order=0))
    token: str = pydantic.Field(
        default="", json_schema_extra=hints(label="Token", order=1, secret=True)
    )
    key: str = pydantic.Field(default="", json_schema_extra=hints(file=True))
    notes: str = pydantic.Field(default="", json_schema_extra=hints(textarea=True))
    prefix: str = pydantic.Field(default="", json_schema_extra=hints(advanced=True))


class _Driver:
    """The least a driver is: open, close and check, on this machine."""

    config = _Box

    def __init__(self) -> None:
        self.open_: dict[str, Sandbox] = {}

    async def open(self, config: _Box, req: OpenRequest) -> Sandbox:
        if req.cpu_count > 4:
            raise ResourceUnmet(f"{config.name} has 4 CPUs, and {req.role!r} asks more")
        if req.progress is not None:
            req.progress(f"opening {req.name}")
        return self.open_.setdefault(
            req.name,
            Sandbox(
                handle=req.name,
                target="local",
                workdir=req.workdir,
                resources=Resources(cpu_count=req.cpu_count or 1),
            ),
        )

    async def close(self, sandbox: Sandbox) -> None:
        self.open_.pop(sandbox.handle, None)

    async def check(self, config: _Box) -> Check:
        return Check(ok=bool(config.host), message=config.host or "no host")


class _Everything(_Driver):
    """A driver with every optional method too."""

    async def sweep(self, config: _Box) -> None:
        self.open_.clear()

    async def discover(self) -> list[_Box]:
        return [_Box(name="found", host="h")]

    async def exec(
        self,
        handle: str,
        argv: Sequence[str],
        stdin: AsyncIterable[bytes],
        stdout: Sink,
        stderr: Sink,
    ) -> int:
        async for chunk in stdin:
            await stdout(chunk)
        await stderr(" ".join(argv).encode())
        return 0


_ALONE = """
import importlib.abc
import sys

class Refuses(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.startswith("hmz.") and name.split(".")[1] != "envdrivers":
            raise ModuleNotFoundError(name)
        return None

sys.meta_path.insert(0, Refuses())
import hmz.envdrivers
import hmz.envdrivers.sharing

every = [one for one in sys.modules if one.startswith("hmz.")]
assert all(one.split(".")[1] == "envdrivers" for one in every), every
for name in ("EnvError", "EnvUnavailable", "EnvConnectionError", "ResourceUnmet"):
    assert getattr(hmz.envdrivers, name).__module__ == "hmz.envdrivers", name
"""


def test_a_driver_imports_nothing_else_of_humanizes() -> None:
    """REQ-ENVDRV-026."""
    ran = subprocess.run(
        [sys.executable, "-c", _ALONE],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert ran.returncode == 0, ran.stderr


def test_the_errors_are_told_apart_as_a_flows_are() -> None:
    """REQ-ENVDRV-026."""
    assert issubclass(EnvUnavailable, EnvError)
    assert issubclass(EnvConnectionError, EnvError)
    assert issubclass(EnvConnectionError, ConnectionError)
    assert not issubclass(ResourceUnmet, EnvError)


def test_a_class_with_the_three_methods_is_a_driver() -> None:
    driver = _Driver()

    assert isinstance(driver, EnvDriver)
    assert not isinstance(driver, CanSweep)
    assert not isinstance(driver, CanDiscover)
    assert not isinstance(driver, CanExec)
    assert not isinstance(object(), EnvDriver)


def test_the_optional_methods_are_told_apart() -> None:
    driver = _Everything()

    assert isinstance(driver, EnvDriver)
    assert isinstance(driver, CanSweep)
    assert isinstance(driver, CanDiscover)
    assert isinstance(driver, CanExec)


def test_open_is_idempotent_by_name_and_close_takes_it_down() -> None:
    driver = _Driver()
    config = _Box(name="mine", host="h")
    said: list[str] = []
    req = OpenRequest(
        name="run-1-box", machine="mine", role="box", workdir="/w", progress=said.append
    )

    async def go() -> tuple[Sandbox, Sandbox]:
        first = await driver.open(config, req)
        again = await driver.open(config, req)
        await driver.close(first)
        return first, again

    first, again = asyncio.run(go())

    assert first == again
    assert first.target == "local"
    assert first.managed
    assert not hasattr(first, "placement_harness")
    assert said == ["opening run-1-box", "opening run-1-box"]
    assert driver.open_ == {}


def test_a_driver_raises_resource_unmet_for_too_much() -> None:
    req = OpenRequest(name="n", machine="mine", role="big", cpu_count=8)

    with pytest.raises(ResourceUnmet, match="'big' asks more"):
        asyncio.run(_Driver().open(_Box(name="mine", host="h"), req))


def test_exec_streams_and_answers_the_status() -> None:
    out: list[bytes] = []
    err: list[bytes] = []

    async def stdin() -> AsyncIterable[bytes]:
        yield b"a"
        yield b"b"

    async def sink(into: list[bytes], chunk: bytes) -> None:
        into.append(chunk)

    status = asyncio.run(
        _Everything().exec(
            "h",
            ["echo", "hi"],
            stdin(),
            lambda chunk: sink(out, chunk),
            lambda chunk: sink(err, chunk),
        )
    )

    assert (status, out, err) == (0, [b"a", b"b"], [b"echo hi"])


def test_a_config_refuses_a_key_it_does_not_declare() -> None:
    with pytest.raises(pydantic.ValidationError, match="hots"):
        _Box.model_validate({"hots": "h"})


def test_a_configs_schema_carries_the_hints() -> None:
    schema = _Box.model_json_schema()
    fields = schema["properties"]

    assert schema["additionalProperties"] is False
    assert fields["host"]["label"] == "Host"
    assert fields["host"]["order"] == 0
    assert fields["token"]["secret"] is True
    assert fields["key"]["file"] is True
    assert fields["notes"]["textarea"] is True
    assert fields["prefix"]["advanced"] is True
    assert "advanced" not in fields["notes"]
    assert fields["name"]["readOnly"] is True
    assert schema["required"] == ["host"]


def test_hints_hold_only_what_is_given() -> None:
    assert hints() == {}
    assert hints(label="L", order=0, secret=False, file=True) == {
        "label": "L",
        "order": 0,
        "file": True,
    }


def test_a_request_crosses_as_json_without_its_callback() -> None:
    req = OpenRequest(
        name="n",
        machine="r",
        role="box",
        workdir="~/w",
        cpu_count=2,
        memory=1 << 30,
        gpu_count=1,
        gpu_memory=1 << 34,
        image="python:3.13",
        needs=frozenset({"ptrace"}),
        labels={"team": "a"},
        progress=print,
    )

    read = OpenRequest.model_validate_json(req.model_dump_json())

    assert "progress" not in req.model_dump()
    assert "progress" not in OpenRequest.model_json_schema()["properties"]
    assert read == req.model_copy(update={"progress": None})


def test_a_request_needs_only_what_is_known() -> None:
    assert {"ptrace"} == NEEDS
    with pytest.raises(pydantic.ValidationError):
        OpenRequest(name="n", machine="r", needs=frozenset({"root"}))  # pyright: ignore[reportArgumentType]


def test_amounts_are_never_negative() -> None:
    with pytest.raises(pydantic.ValidationError):
        OpenRequest(name="n", machine="r", memory=-1)
    with pytest.raises(pydantic.ValidationError):
        Resources(gpu_count=-1)


@pytest.mark.parametrize(
    "target",
    [
        "local",
        "ssh://me@host:22",
        "docker://local/humanize-box-1",
        "apple-container://humanize-box-1",
        "slurm://cluster/123",
        "exec://e2b.abc?argv=python",
    ],
)
def test_a_sandbox_crosses_as_json(target: str) -> None:
    sandbox = Sandbox(
        handle="h",
        target=target,
        workdir="/w",
        resources=Resources(
            cpu_count=2, memory=1 << 30, gpu_count=1, gpu_memory=1 << 34
        ),
        managed=False,
    )

    assert Sandbox.model_validate_json(sandbox.model_dump_json()) == sandbox

    with_path = Sandbox(
        handle="h",
        target=target,
        workdir="/w",
        path=("~/.local/bin", "/opt/tools/bin"),
    )
    assert Sandbox.model_validate_json(with_path.model_dump_json()) == with_path

    for bad in ("relative", "/a:/b", "/bad\npath"):
        with pytest.raises(pydantic.ValidationError):
            Sandbox(handle="h", target=target, workdir="/w", path=(bad,))


def test_a_check_crosses_as_json() -> None:
    check = Check(ok=False, message="no daemon", resources=None)

    assert Check.model_validate_json(check.model_dump_json()) == check
    assert Check(ok=True).resources is None


def test_discover_answers_named_configs() -> None:
    found = asyncio.run(_Everything().discover())

    assert [one.name for one in found] == ["found"]
