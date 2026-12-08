"""An env backend package, opened by an `-e`, called through its host, worked in for real.

The backend is a package the test writes into the workspace's `.hmz/backends/`: an `hmz.toml`
and a module, found as any project's backend is and run in a host process of its own. Its
runtimes say which way its machines are reached -- this machine itself (`local`); an
`exec://` target whose prefix is a script of the test's that runs what it is handed under a
home of its own; or the bridge, through the backend's own `exec`, under that home too -- and
how many CPUs it hands out, so that a role asking for more is refused and moved down the
runtime's fallback list. Over the anchor, files and commands go through a real coganchor
controller, which ships `coganchor` into that home.
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import shlex
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from hmz import state
from hmz.coganchor import settings
from hmz.coganchor.machines import AnchoredConfig
from hmz.flows import (
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvBackendKind,
    EnvCollection,
    EnvPool,
    EnvPoolCollection,
    FilesEnvMixin,
    ResourceUnmet,
    ShellEnvMixin,
)
from hmz.runtime.backending.finding import named
from hmz.runtime.backending.hosting import hosted
from hmz.runtime.flowing.declaring import env_roles, pool_roles
from hmz.runtime.flowing.environing import MachineEnvDriver
from hmz.runtime.flowing.environments import local_env, open_env, probe, settle
from hmz.runtime.flowing.pooling import Ask, Pool
from hmz.runtime.flowing.specs import EnvSpec, parse_envs

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.runtime.flowing.declaring import EnvRole
    from hmz.runtime.flowing.spi import EnvDriver

#: How long anything here may take before it is a hang.
PATIENCE = 60.0

MANIFEST = """\
format = "0"
type = "env-backend"
id = "fake"
name = "Fake"
[backend]
object = "fake_backend:FakeBackend"
env-mixins = ["cpu", "memory"]
pool = "compute"
address = 'log-[a-z]+'
"""

#: A backend whose machines are this one, reached one of three ways, and which keeps a log of
#: every call it is asked.
MODULE = """
import asyncio
import contextlib
import os
from urllib.parse import quote

from hmz.envbackends import Check, Config, Resources, ResourceUnmet, Sandbox


class FakeConfig(Config):
    way: str = "local"
    prefix: str = ""
    home: str = ""
    cpus: int = 4
    log: str = ""
    limits: str = "all"
    homed: str = ""


def _logged(config, line):
    if config.log:
        with open(config.log, "a") as held:
            held.write(line + "\\n")


class FakeBackend:
    config = FakeConfig

    def __init__(self):
        self.configs = {}

    async def open(self, config, req):
        _logged(config, f"open {config.name} {req.cpu_count}")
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


def _role() -> EnvRole:
    """The environment role every machine here is opened for: two CPUs."""
    (role,) = env_roles(Envs, globals(), {})
    return role


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A workspace whose `.hmz/backends/fake` is the backend, the test working in it."""
    ws = tmp_path / "ws"
    package = ws / ".hmz" / "backends" / "fake"
    package.mkdir(parents=True)
    (package / "hmz.toml").write_text(MANIFEST)
    (package / "fake_backend.py").write_text(MODULE)
    monkeypatch.chdir(ws)
    yield ws
    found = named("fake")
    if found is not None:
        hosted(found).stop()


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
    """Writes the backend's runtimes down, by name."""

    def change(kept: dict[str, Any]) -> None:
        kept.setdefault("runtimes", {})["fake"] = runtimes

    settings.changes(change)


async def _worked(driver: EnvDriver) -> list[str]:
    """Runs a command, writes and reads a file and derives a scratch directory; says what."""
    await probe(driver)
    status, out, _ = await driver.exec(
        ["/bin/sh", "-c", 'uname -s; echo "$HOME"'], timeout=PATIENCE
    )
    assert status == 0
    await driver.write("note.txt", b"written there\n")
    assert await driver.read("note.txt") == b"written there\n"
    scratch = await driver.derive_scratch("s1")
    await scratch.write("inside", b"x")
    assert [one.name for one in await scratch.list(".")] == ["inside"]
    await driver.destroy_scratch("s1")
    return out.splitlines()


def _spec(runtime: str, workdir: Path) -> EnvSpec:
    """An `-e box=fake@<runtime>/<workdir>`, read as `-e` reads it."""
    (spec,) = parse_envs([f"box=fake@{runtime}{workdir}"])
    assert spec.backend == "fake"
    return spec


async def test_a_terminal_here_starts_once_a_host_was_stopped(
    workspace: Path, tmp_path: Path
) -> None:
    """A host let go of leaves nothing a program forked here would close.

    Its pipe's numbers are free once it is stopped, and the next pipe opened takes one: the
    one `ptyprocess` reports a failed exec on, which a forked child closing for the host's
    sake would leave the child running this process instead of the program.
    """
    _saved(t={"way": "local", "log": str(tmp_path / "backend.log")})
    driver = open_env(_spec("t", workspace), _role())
    await asyncio.wait_for(probe(driver), PATIENCE)
    await driver.close()
    # The workspace opened first: its own host's pipes are not the numbers freed below.
    here = local_env(workspace)
    found = named("fake")
    assert found is not None
    hosted(found).stop()

    try:
        pty = await here.pty(["/bin/sh", "-c", "echo up"], cols=80, rows=24)
        seen = b""
        async with asyncio.timeout(PATIENCE):
            while b"up" not in seen:
                piece = await pty.read()
                assert piece, seen
                seen += piece
            assert await pty.wait() == 0
    finally:
        await here.close()


async def test_a_backend_whose_sandbox_is_this_machine_works_here(
    workspace: Path, tmp_path: Path
) -> None:
    log = tmp_path / "backend.log"
    _saved(t={"way": "local", "log": str(log)})
    driver = open_env(_spec("t", workspace), _role())
    assert isinstance(driver, MachineEnvDriver)

    out = await asyncio.wait_for(_worked(driver), PATIENCE)
    placement = driver.placement()
    resources = (driver.cpu_count, driver.memory)
    await driver.close()

    assert out[0] == platform.system()
    assert out[1] == str(Path.home())
    assert (workspace / "note.txt").read_bytes() == b"written there\n"
    assert placement.machine is None
    assert str(placement.backend) == "fake"
    assert resources == (2, 1 << 30)
    assert log.read_text().splitlines() == ["sweep t", "open t 2", "close t"]


async def test_a_sandbox_saying_nothing_of_what_it_has_is_measured_here(
    workspace: Path,
) -> None:
    _saved(t={"way": "local", "limits": "none"})
    driver = open_env(_spec("t", workspace))
    await asyncio.wait_for(probe(driver), PATIENCE)
    had = (driver.cpu_count, driver.memory)
    await driver.close()

    # What this machine has, as the kernel says it, not what an empty answer would be.
    assert had[0] >= 1
    assert had[1] == psutil.virtual_memory().total


@pytest.mark.parametrize("way", ["prefix", "bridge"])
async def test_a_backend_whose_sandbox_is_an_exec_target_is_reached_over_an_anchor(
    workspace: Path, tmp_path: Path, way: str
) -> None:
    log = tmp_path / "backend.log"
    prefix = _prefix(tmp_path)
    far = tmp_path / "far-home"
    _saved(t={"way": way, "prefix": str(prefix), "home": str(far), "log": str(log)})
    driver = open_env(_spec("t", workspace), _role())

    out = await asyncio.wait_for(_worked(driver), PATIENCE)
    placement = driver.placement()
    await driver.close()

    assert out[0] == platform.system()
    # Every command ran where the target put it: under the far home.
    assert out[1] == str(far)
    assert (workspace / "note.txt").read_bytes() == b"written there\n"
    assert placement.machine is not None
    assert (far / ".cache" / "hmz").is_dir()
    assert log.read_text().splitlines() == ["sweep t", "open t 2", "close t"]


async def test_what_a_sandbox_leaves_unsaid_of_its_resources_is_read_off_the_machine(
    workspace: Path, tmp_path: Path
) -> None:
    _saved(t={"way": "local", "limits": "memory"})
    driver = open_env(_spec("t", workspace), _role())

    await asyncio.wait_for(probe(driver), PATIENCE)
    resources = (driver.cpu_count, driver.memory)
    await driver.close()

    assert resources == (os.cpu_count(), 1 << 30)


async def test_a_home_a_backend_reads_a_workdir_under_is_where_it_works(
    workspace: Path, tmp_path: Path
) -> None:
    """`~/w` answered as `<homed>/w` is worked in there, not under the far home."""
    prefix = _prefix(tmp_path)
    far = tmp_path / "far-home"
    homed = tmp_path / "homed"
    (homed / "w").mkdir(parents=True)
    _saved(
        t={
            "way": "prefix",
            "prefix": str(prefix),
            "home": str(far),
            "homed": str(homed),
        }
    )
    (spec,) = parse_envs(["box=fake@t/~/w"])
    driver = open_env(spec, _role())

    try:
        await asyncio.wait_for(probe(driver), PATIENCE)
        await driver.write("note.txt", b"there\n")
        placement = driver.placement()
    finally:
        await driver.close()

    assert (homed / "w" / "note.txt").read_bytes() == b"there\n"
    assert not (far / "w").exists()
    assert isinstance(placement.machine, AnchoredConfig)
    assert placement.machine.anchor.workspace == str(homed / "w")
    # Its mirror is kept with the machine, which took it away as it closed.
    shadow = placement.machine.anchor.shadow
    assert shadow is not None
    assert Path(shadow).is_relative_to(state() / "envs" / "mirrors")
    assert not Path(shadow).parent.exists()


async def test_a_runtime_short_of_what_a_role_asks_falls_back_down_its_list(
    workspace: Path, tmp_path: Path
) -> None:
    log = tmp_path / "backend.log"
    _saved(
        small={"cpus": 1, "log": str(log), "fallback": ["fake:big"]},
        big={"cpus": 8, "log": str(log)},
    )
    spec = _spec("small", workspace)
    role = _role()
    moved: list[str] = []

    said, driver = await asyncio.wait_for(
        settle(spec, open_env(spec, role), role, moved=moved.append), PATIENCE
    )
    await driver.close()

    assert said.provider == "big"
    assert said.workdir == spec.workdir
    assert "fake:small cannot hold 'box'" in moved[0]
    assert "hands out 1 CPUs" in moved[0]
    assert log.read_text().splitlines() == [
        "sweep small",
        "open small 2",
        "sweep big",
        "open big 2",
        "close big",
    ]


async def test_a_machine_nobody_saved_is_the_runtime_its_address_is(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "backend.log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    (spec,) = parse_envs([f"box=fake@[log-it]{workspace}"])
    assert spec.provider == "[log-it]"
    driver = open_env(spec, _role())

    out = await asyncio.wait_for(_worked(driver), PATIENCE)
    await driver.close()

    assert out[0] == platform.system()
    # Opened as a saved runtime is, of none: what the address said, named "".
    assert log.read_text().splitlines() == ["sweep ", "open  2", "close "]


async def test_a_backend_discovers_where_it_is_told_to_look(workspace: Path) -> None:
    found = named("fake")
    assert found is not None
    host = hosted(found)

    assert "address" in await host.can()
    assert [one["name"] for one in await host.discover()] == ["found-here"]
    assert [one["name"] for one in await host.discover("there")] == ["found-there"]
    del workspace


async def test_a_backends_config_reads_settings_reaching_nothing(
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


async def test_a_runtime_nobody_saved_is_refused(workspace: Path) -> None:
    from hmz.flows import EnvUnavailable

    with pytest.raises(EnvUnavailable, match="no fake runtime is saved as 'gone'"):
        open_env(
            EnvSpec("box", EnvBackendKind("fake"), "gone", PurePosixPath(workspace)),
            _role(),
        )


async def test_a_pool_acquires_each_machine_of_its_own_under_its_total(
    workspace: Path, tmp_path: Path
) -> None:
    log = tmp_path / "backend.log"
    _saved(t={"log": str(log)})
    (role,) = pool_roles(Pools, globals(), {})
    spec = _spec("t", workspace)

    async def source(asked: EnvRole) -> EnvDriver:
        return (await settle(spec, open_env(spec, asked), asked))[1]

    pool = Pool(role, source)
    ask = Ask(2, 0, 0, 0)
    order: list[str] = []

    holding = asyncio.Event()
    working = asyncio.Event()

    async def acquired(name: str, *, hold: bool) -> None:
        await pool.take(ask)
        order.append(f"took {name}")
        driver = await pool.source(role.env)
        try:
            await driver.write(f"{name}.txt", name.encode())
            if hold:
                working.set()
                await holding.wait()
        finally:
            await driver.close()
            order.append(f"gave {name}")
            await pool.give(ask)

    first = asyncio.ensure_future(acquired("first", hold=True))
    await asyncio.wait_for(working.wait(), PATIENCE)
    second = asyncio.ensure_future(acquired("second", hold=False))
    await asyncio.sleep(0.5)
    # The pool holds two CPUs at once, which the first has: the second waits for them.
    assert order == ["took first"]
    holding.set()
    await asyncio.wait_for(asyncio.gather(first, second), PATIENCE)

    assert order == ["took first", "gave first", "took second", "gave second"]
    assert (workspace / "first.txt").read_text() == "first"
    assert (workspace / "second.txt").read_text() == "second"
    assert log.read_text().splitlines() == [
        "sweep t",
        "open t 2",
        "close t",
        "sweep t",
        "open t 2",
        "close t",
    ]


def test_a_role_short_of_every_runtime_is_refused_naming_each(
    workspace: Path, tmp_path: Path
) -> None:
    _saved(small={"cpus": 1, "log": str(tmp_path / "log")})
    spec = _spec("small", workspace)
    role = _role()

    async def settled() -> None:
        await settle(spec, open_env(spec, role), role)

    with pytest.raises(ResourceUnmet, match="hands out 1 CPUs"):
        asyncio.run(settled())


#: The host's methods, as prot publishes them.
PUBLISHED = (
    Path(__file__).resolve().parents[3] / "prot" / "envbackend" / "host.openrpc.json"
)


def test_the_host_serves_the_methods_prot_publishes() -> None:
    from hmz.envbackends.host import METHODS

    said = json.loads(PUBLISHED.read_text("utf-8"))
    called = {one["name"] for one in said["methods"] if not one.get("x-notification")}

    assert said["openrpc"].startswith("1.3")
    assert called == set(METHODS)
