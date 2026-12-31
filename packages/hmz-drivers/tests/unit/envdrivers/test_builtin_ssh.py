"""Humanize's own ssh driver, `envdrivers/builtin/ssh/`, with coganchor stood in for."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pydantic
import pytest

import hmz.envdrivers
from hmz.coganchor import transport
from hmz.envdrivers import (
    CanAddress,
    CanDiscover,
    CanSweep,
    EnvDriver,
    EnvUnavailable,
    OpenRequest,
    Resources,
)

if TYPE_CHECKING:
    from types import ModuleType

#: The package, as it is shipped.
PACKAGE = Path(hmz.envdrivers.__file__).parent / "builtin" / "ssh"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "ssh_driver", PACKAGE / "ssh_driver" / "__init__.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("ssh_driver", module)
    spec.loader.exec_module(module)
    return module


ssh = _module()
sshconfig: Any = importlib.import_module("ssh_driver.sshconfig")
SSHConfig: Any = ssh.SSHConfig


def test_the_package_says_what_it_is() -> None:
    said = tomllib.loads((PACKAGE / "hmz.toml").read_text())

    assert (said["type"], said["id"]) == ("env-driver", "ssh")
    assert said["driver"]["object"] == "hmz.envdrivers.builtin.ssh.ssh_driver:SSHDriver"
    assert said["driver"]["pool"] == "accelerated"
    assert said["driver"]["here-default"] is False


@pytest.mark.parametrize(
    ("address", "takes"),
    [
        ("me@box", True),
        ("box:2222", True),
        ("me@box.example.com:22", True),
        ("alias_1", True),
        ("", False),
        ("-oProxyCommand=x", False),
        ("a b", False),
        ("me@", False),
        ("box:port", False),
    ],
)
def test_what_it_takes_in_brackets_is_an_ssh_destination(
    address: str, takes: bool
) -> None:
    import re

    said = tomllib.loads((PACKAGE / "hmz.toml").read_text())

    assert bool(re.fullmatch(said["driver"]["address"], address)) is takes


def test_it_opens_sweeps_nothing_and_discovers_and_takes_addresses() -> None:
    driver = ssh.SSHDriver()

    assert isinstance(driver, EnvDriver)
    assert isinstance(driver, CanDiscover)
    assert isinstance(driver, CanAddress)
    assert not isinstance(driver, CanSweep)


# ------------------------------------------------------------------------------ config


def test_a_runtime_is_dialled_with_everything_it_says() -> None:
    runtime = SSHConfig(
        name="gpu", host="10.0.0.1", user="me", port=2222, alias="gpu-alias"
    )

    assert runtime.target().startswith("ssh://me@gpu-alias:2222?")
    assert "HostName=10.0.0.1" in runtime.target()
    assert SSHConfig(name="box", host="box.example").target() == "ssh://box.example"


def test_a_runtime_reads_every_key_it_was_saved_with() -> None:
    runtime = SSHConfig.model_validate(
        {
            "name": "gpu",
            "host": "h",
            "user": "me",
            "port": "22",
            "identity_file": "~/.ssh/k",
            "proxy_jump": "bastion",
            "options": {"ConnectTimeout": "5"},
            "alias": "",
            "config": "",
            "workdir": "~/w",
            "fallback": ["docker:box"],
            "made": "typed",
        }
    )

    assert runtime.settings() == (
        ("IdentityFile", "~/.ssh/k"),
        ("ProxyJump", "bastion"),
        ("ConnectTimeout", "5"),
    )
    assert runtime.fallback == ("docker:box",)


@pytest.mark.parametrize(
    "said",
    [
        {"name": "x"},
        {"name": "x", "host": "-oProxyCommand=y"},
        {"name": "x", "host": "h", "port": 70000},
        {"name": "x", "host": "h", "options": {"Port": "22"}},
        {"name": "x", "host": "h", "options": {"F": "/c"}},
        {"name": "x", "host": "h", "options": {"X": ""}},
        {"name": "x", "host": "h", "identity_file": 'a"b'},
        {"name": "x", "host": "h", "workdir": "relative"},
        {"name": "x", "host": "h", "fallback": ["ssh:x"]},
        {"name": "x", "host": "h", "fallback": ["local:x"]},
        {"name": "x", "host": "h", "fallback": ["docker:a", "docker:a"]},
        {"name": "x", "host": "h", "made": "guessed"},
        {"name": "x", "host": "h", "colour": "red"},
        {"name": "-x", "host": "h"},
    ],
)
def test_a_runtime_that_is_not_one_is_refused(said: dict[str, Any]) -> None:
    with pytest.raises(pydantic.ValidationError):
        SSHConfig.model_validate(said)


# -------------------------------------------------------------------------------- open


async def test_opening_answers_the_host_as_it_is_and_never_takes_it_down() -> None:
    driver = ssh.SSHDriver()
    runtime = SSHConfig(name="gpu", host="gpu.lan", user="me", port=2222)

    box = await driver.open(
        runtime, OpenRequest(name="hmz-gpu-box-1", machine="gpu", workdir="~/w")
    )

    assert (box.handle, box.target, box.workdir) == (
        "gpu",
        "ssh://me@gpu.lan:2222",
        "~/w",
    )
    assert not box.managed
    assert "resources" not in box.model_fields_set, "what it has is found, not said"
    await driver.close(box)


@pytest.mark.parametrize(
    ("address", "target"),
    [
        ("me@box:22", "ssh://me@box:22"),
        ("alias", "ssh://alias"),
        ("box:2200", "ssh://box:2200"),
    ],
)
async def test_an_address_is_the_host_nobody_saved(address: str, target: str) -> None:
    runtime = await ssh.SSHDriver().address(address)

    assert runtime.name == ""
    assert runtime.target() == target


@pytest.mark.parametrize("address", ["", "-oProxyCommand=x", "a b", "box:99999"])
async def test_an_address_that_is_no_ssh_host_is_unavailable(address: str) -> None:
    with pytest.raises(EnvUnavailable, match="not an ssh host"):
        await ssh.SSHDriver().address(address)


# ---------------------------------------------------------------------------- discover


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Any]:
    asked: list[Any] = []

    def aliases(config: str | None = None) -> list[str]:
        asked.append(config)
        return ["gpu", "box.lan", "my+host", "_x", "_", "-no"]

    monkeypatch.setattr(sshconfig, "aliases", aliases)
    monkeypatch.setattr(sshconfig, "default", lambda: tmp_path / "own")
    return asked


async def test_the_hosts_of_the_users_ssh_config_are_discovered_by_alias(
    config: list[Any],
) -> None:
    found = await ssh.SSHDriver().discover()

    assert [(one.name, one.alias, one.made, one.config) for one in found] == [
        ("gpu", "gpu", "imported", ""),
        ("box.lan", "box.lan", "imported", ""),
        ("my-host", "my+host", "imported", ""),
        ("x", "_x", "imported", ""),
        ("", "_", "imported", ""),
    ]
    assert config == [None]


async def test_the_hosts_of_another_config_are_discovered_reading_it(
    config: list[Any], tmp_path: Path
) -> None:
    other = tmp_path / "other"

    (first, *_) = await ssh.SSHDriver().discover(str(other))

    assert first.config == str(other.resolve())
    assert config == [str(other)]


# ------------------------------------------------------------------------------- check


class Process:
    def __init__(self, status: int, out: bytes, err: bytes) -> None:
        self.returncode = status
        self._said = (out, err)

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._said

    def kill(self) -> None:
        pass

    async def wait(self) -> int:
        return self.returncode


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every command a check runs, answered with what the test puts first in the list."""
    asked: list[Any] = []

    class Road:
        def __init__(self, target: str) -> None:
            self.target = target

        @classmethod
        def to(cls, target: str) -> Road:
            return cls(target)

        def line(self, argv: list[str]) -> list[str]:
            return ["ssh", self.target, *argv]

    async def started(*argv: str, **kwargs: Any) -> Process:
        asked.append((argv, kwargs))
        return asked.pop(0)

    monkeypatch.setattr(transport, "Road", Road)
    monkeypatch.setattr(transport.Target, "parse", str)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", started)
    return asked


async def test_a_host_is_asked_what_a_run_asks_it(ran: list[Any]) -> None:
    ran.append(
        Process(
            0,
            b"home=/home/me\ncpus=8\nmemkb=1024\ncuda=1\n"
            b"gpu=0, GPU-a, 100\ngpu=1, GPU-b, 80\n",
            b"",
        )
    )

    said = await ssh.SSHDriver().check(SSHConfig(name="gpu", host="gpu", user="me"))

    assert said.ok
    assert said.message == "home: /home/me"
    assert said.resources == Resources(
        cpu_count=8, memory=1024 * 1024, gpu_count=1, gpu_memory=80 << 20
    )
    ((argv, kwargs),) = ran
    assert argv[:2] == ("ssh", "ssh://me@gpu")
    assert kwargs["start_new_session"] is True
    assert kwargs["env"]["SSH_ASKPASS_REQUIRE"] == "never"


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ((255, b"", b"Permission denied\n\n"), "Permission denied"),
        ((255, b"", b""), "exit status 255"),
        ((0, b"garbled", b""), "said nothing of its home"),
    ],
)
async def test_a_host_that_does_not_answer_says_why(
    ran: list[Any], answer: tuple[int, bytes, bytes], why: str
) -> None:
    ran.append(Process(*answer))

    said = await ssh.SSHDriver().check(SSHConfig(name="gpu", host="gpu"))

    assert not said.ok
    assert why in said.message


async def test_ssh_config_path_validates_and_reaches_sandbox() -> None:
    cfg = SSHConfig(
        name="hpc",
        host="hpc.example",
        path=("~/.local/bin", "/opt/modules/node/bin", "~"),
    )
    box = await ssh.SSHDriver().open(
        cfg, OpenRequest(name="r1", machine="hpc", workdir="/srv/work")
    )
    assert box.path == ("~/.local/bin", "/opt/modules/node/bin", "~")

    for bad in ("relative/bin", "/a:/b", "/bad\npath", '/bad"path'):
        with pytest.raises(pydantic.ValidationError):
            SSHConfig(name="hpc", host="hpc.example", path=(bad,))
