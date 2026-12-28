"""An env driver package, opened by an `-e`, imported into this process, worked in for real.

The driver is a package the test writes into the workspace's `.hmz/envdrivers/`: an `hmz.toml`
and a module, installed into the user's data directory, imported into this process and called on a
loop of its own there. Its
runtimes say which way its machines are reached -- this machine itself (`local`); an
`exec://` target whose prefix is a script of the test's that runs what it is handed under a
home of its own; or the bridge, through the driver's own `exec`, under that home too -- and
how many CPUs it hands out, so that a role asking for more is refused and moved down the
runtime's fallback list. Over the anchor, files and commands go through a real coganchor
controller, which ships `coganchor` into that home.
"""

from __future__ import annotations

import asyncio
import contextlib
import shlex
import sys
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers._internal import settings
from hmz.drivers.envdriving import loaded, user
from hmz.drivers.envdriving.finding import named
from hmz.drivers.envdriving.hosting import hosted
from hmz.flows import (
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvCollection,
    EnvError,
    EnvPool,
    EnvPoolCollection,
    EnvUnavailable,
    FilesEnvMixin,
    ShellEnvMixin,
)
from tests.support.daemon.placing import placed

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


#: How long anything here may take before it is a hang.
PATIENCE = 60.0

MANIFEST = """\
format = "0"
type = "env-driver"
id = "fake"
name = "Fake"
[driver]
object = "fake_driver:FakeDriver"
env-mixins = ["cpu", "memory"]
pool = "compute"
address = 'log-[a-z]+'
"""

#: A driver whose machines are this one, reached one of three ways, and which keeps a log of
#: every call it is asked.
MODULE = """
import asyncio
import contextlib
import os
from urllib.parse import quote

from hmz.envdrivers import Check, Config, Resources, ResourceUnmet, Sandbox


class FakeConfig(Config):
    way: str = "local"
    prefix: str = ""
    home: str = ""
    cpus: int = 4
    log: str = ""
    limits: str = "all"
    homed: str = ""
    hang: bool = False
    unfenced: bool | None = None


#: The process and the thread each `open` was called in.
OPENED = []


def _logged(config, line):
    if config.log:
        with open(config.log, "a") as held:
            held.write(line + "\\n")


class FakeDriver:
    config = FakeConfig

    def __init__(self):
        self.configs = {}

    def unfenced(self, config):
        return config.unfenced

    async def open(self, config, req):
        import threading

        OPENED.append((os.getpid(), threading.current_thread().name))
        _logged(config, f"open {config.name} {req.cpu_count}")
        if config.hang:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                _logged(config, f"given up {config.name}")
                raise
        if req.cpu_count > config.cpus:
            raise ResourceUnmet(f"{config.name} hands out {config.cpus} CPUs")
        req.progress and req.progress("up")
        self.configs[req.name] = config
        target = {
            "local": "local",
            "prefix": f"exec://{req.name}?argv={quote(config.prefix, safe='/')}",
            "bridge": "exec",
        }[config.way]
        workdir = req.workdir
        if config.homed and workdir.startswith("~"):
            workdir = config.homed + workdir[1:]
        if config.limits == "none":
            return Sandbox(handle=f"{req.name}@{config.home}", target=target, workdir=workdir)
        given = (
            Resources(cpu_count=req.cpu_count or 1, memory=1 << 30)
            if config.limits == "all"
            else Resources(memory=1 << 30)
        )
        return Sandbox(
            handle=f"{req.name}@{config.home}",
            target=target,
            workdir=workdir,
            resources=given,
        )

    async def close(self, sandbox):
        name = sandbox.handle.partition("@")[0]
        config = self.configs.pop(name, None)
        if config is not None:
            _logged(config, f"close {config.name}")

    async def check(self, config):
        if config.name == "broken":
            raise KeyError("nothing here")
        return Check(ok=True, message="here")

    async def sweep(self, config):
        _logged(config, f"sweep {config.name}")

    async def discover(self, source=""):
        return [FakeConfig(name=f"found-{source or 'here'}")]

    async def address(self, address):
        return FakeConfig(log=os.environ["FAKE_LOG"], home=address)

    async def exec(self, handle, argv, stdin, stdout, stderr):
        env = dict(os.environ)
        env.pop("XDG_CACHE_HOME", None)
        env["HOME"] = handle.partition("@")[2]
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        async def feed():
            with contextlib.suppress(OSError):
                async for chunk in stdin:
                    process.stdin.write(chunk)
                    await process.stdin.drain()
                process.stdin.close()

        async def pump(source, sink):
            while data := await source.read(1 << 16):
                await sink(data)

        feeding = asyncio.ensure_future(feed())
        try:
            await asyncio.gather(pump(process.stdout, stdout), pump(process.stderr, stderr))
            return await process.wait()
        finally:
            feeding.cancel()
            if process.returncode is None:
                process.kill()
                await process.wait()
"""


class Box(Env, ShellEnvMixin, FilesEnvMixin, CPUEnvMixin):
    _cpu_count = 2


class Boxes(EnvPool[Box], CPUEnvPoolMixin):
    max_cpu_count = 2
    total_cpu_count = 2


class Envs(EnvCollection):
    box: Box


class Pools(EnvPoolCollection):
    boxes: Boxes


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A workspace whose `.hmz/envdrivers/fake` is the driver, the test working in it."""
    ws = tmp_path / "ws"
    package = ws / ".hmz" / "envdrivers" / "fake"
    package.mkdir(parents=True)
    (package / "hmz.toml").write_text(MANIFEST)
    (package / "fake_driver.py").write_text(MODULE)
    monkeypatch.chdir(ws)
    installed = placed(package)
    yield ws
    found = named("fake")
    if found is not None:
        hosted(found).stop()
    # Each test's driver is a package of its own, at a path of its own: the module the last
    # one imported would refuse the next as a module of its name imported from elsewhere.
    loaded.forget()
    sys.modules.pop("fake_driver", None)
    with contextlib.suppress(ValueError):
        sys.path.remove(str(installed))


def _prefix(tmp_path: Path) -> Path:
    """The script an `exec://` target puts in front of every command, run under `far-home`."""
    far = tmp_path / "far-home"
    far.mkdir(exist_ok=True)
    prefix = tmp_path / "prefix.sh"
    prefix.write_text(
        f'#!/bin/sh\nunset XDG_CACHE_HOME\nexec env HOME={shlex.quote(str(far))} "$@"\n'
    )
    prefix.chmod(0o755)
    return prefix


def _saved(**runtimes: dict[str, Any]) -> None:
    """Writes the driver's runtimes down, by name."""

    def change(kept: dict[str, Any]) -> None:
        kept.setdefault("runtimes", {})["fake"] = runtimes

    settings.changes(change)


async def test_a_driver_whose_module_is_imported_from_elsewhere_is_refused(
    workspace: Path,
) -> None:
    package = user() / "fake"
    (package / "hmz.toml").write_text(
        MANIFEST.replace("fake_driver:FakeDriver", "json:JSONDecoder")
    )
    found = named("fake")
    assert found is not None

    with pytest.raises(
        EnvUnavailable, match="a module json is imported from elsewhere"
    ):
        await hosted(found).can()


async def test_what_a_driver_raises_besides_the_flow_apis_errors_is_an_env_error(
    workspace: Path,
) -> None:
    found = named("fake")
    assert found is not None

    with pytest.raises(EnvError, match="KeyError: 'nothing here'"):
        await hosted(found).check({"name": "broken"})


def _lines(log: Path) -> list[str]:
    """What the driver logged so far."""
    return log.read_text().splitlines() if log.exists() else []


async def _said(log: Path, line: str) -> None:
    """Waits for the driver to log a line."""
    for _ in range(int(PATIENCE / 0.05)):
        if line in _lines(log):
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"the driver never said {line!r}")


async def test_an_open_given_up_cancels_the_drivers_own_coroutine(
    workspace: Path, tmp_path: Path
) -> None:
    from hmz.envdrivers import OpenRequest

    log = tmp_path / "driver.log"
    found = named("fake")
    assert found is not None
    host = hosted(found)
    opening = asyncio.ensure_future(
        host.open(
            {"name": "t", "hang": True, "log": str(log)},
            OpenRequest(name="t", machine="t", workdir=str(workspace)),
        )
    )
    await _said(log, "open t 0")
    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening

    await _said(log, "given up t")
    assert log.read_text().splitlines() == ["open t 0", "given up t"]


async def test_a_driver_discovers_where_it_is_told_to_look(workspace: Path) -> None:
    found = named("fake")
    assert found is not None
    host = hosted(found)

    assert "address" in await host.can()
    assert [one["name"] for one in await host.discover()] == ["found-here"]
    assert [one["name"] for one in await host.discover("there")] == ["found-there"]
    del workspace


async def test_a_drivers_config_reads_settings_reaching_nothing(
    workspace: Path,
) -> None:
    from hmz.flows import EnvUnavailable

    found = named("fake")
    assert found is not None
    host = hosted(found)

    read = await host.validate({"name": "box", "cpus": 2})
    assert (read["name"], read["cpus"], read["way"]) == ("box", 2, "local")
    with pytest.raises(EnvUnavailable, match="cpus"):
        await host.validate({"name": "box", "cpus": "many"})
    with pytest.raises(EnvUnavailable, match="misspelt"):
        await host.validate({"name": "box", "misspelt": 1})
    del workspace
