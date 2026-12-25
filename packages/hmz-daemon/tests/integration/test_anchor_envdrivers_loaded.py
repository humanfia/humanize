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
import os
import platform
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import psutil
import pytest

import hmz.daemon._internal.places as _hmz_places
from hmz.coganchor.machines import AnchoredConfig
from hmz.daemon._internal import settings
from hmz.daemon._internal.places import state
from hmz.flows import (
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvCollection,
    EnvDriverKind,
    EnvError,
    EnvPool,
    EnvPoolCollection,
    EnvUnavailable,
    FilesEnvMixin,
    ResourceUnmet,
    ShellEnvMixin,
)
from hmz.runtime.envdriving import install, loaded, user
from hmz.runtime.envdriving.finding import named
from hmz.runtime.envdriving.hosting import hosted
from hmz.runtime.flowing.declaring import env_roles, pool_roles
from hmz.runtime.flowing.environing import MachineEnvDriver
from hmz.runtime.flowing.environments import open_env, probe, settle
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


def _role() -> EnvRole:
    """The environment role every machine here is opened for: two CPUs."""
    (role,) = env_roles(Envs, globals(), {})
    return role


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A workspace whose `.hmz/envdrivers/fake` is the driver, the test working in it."""
    ws = tmp_path / "ws"
    package = ws / ".hmz" / "envdrivers" / "fake"
    package.mkdir(parents=True)
    (package / "hmz.toml").write_text(MANIFEST)
    (package / "fake_driver.py").write_text(MODULE)
    monkeypatch.chdir(ws)
    installed = install(str(package))
    yield ws
    found = named("fake")
    if found is not None:
        hosted(found).stop()
    # Each test's driver is a package of its own, at a path of its own: the module the last
    # one imported would refuse the next as a module of its name imported from elsewhere.
    loaded.forget()
    sys.modules.pop("fake_driver", None)
    with contextlib.suppress(ValueError):
        sys.path.remove(str(installed.root))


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
    assert spec.driver == "fake"
    return spec


def test_only_the_installed_env_driver_can_supply_a_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.daemon.api.envdrivers import listed
    from hmz.runtime.doing.runtimes import Runtimes

    monkeypatch.chdir(tmp_path)
    source = tmp_path / ".hmz" / "envdrivers" / "fake"
    source.mkdir(parents=True)
    (source / "hmz.toml").write_text(MANIFEST)
    module = source / "fake_driver.py"
    marker = tmp_path / "imported"
    module.write_text(
        MODULE
        + f"\nfrom pathlib import Path\nPath({str(marker)!r}).write_text('first')\n"
    )
    listed()
    assert "fake" not in {one.id for one in Runtimes().drivers()}
    assert not marker.exists()

    install(str(source))
    module.write_text(module.read_text().replace("'first'", "'edited'"))
    assert not marker.exists()
    active = next(one for one in Runtimes().drivers() if one.id == "fake")
    assert active.source == "user"
    assert active.schema is not None
    assert active.schema["title"] == "FakeConfig"
    assert marker.read_text() == "first"
    install(str(source))
    # A process that already loaded the driver keeps its classes until restart.
    subprocess.run(
        [
            sys.executable,
            "-Pc",
            "from hmz.runtime.doing.runtimes import Runtimes; Runtimes().drivers()",
        ],
        check=True,
        timeout=60,
    )
    assert marker.read_text() == "edited"


async def test_a_driver_is_called_in_this_process_on_a_loop_of_its_own(
    workspace: Path, tmp_path: Path
) -> None:
    """Imported here, after hmz on the path, and called on the host's thread however asked.

    The machine is opened on a thread of its own with a loop of its own (`open_now`) and
    closed from this test's loop: both calls reach the driver on the one loop it was made for.
    """
    log = tmp_path / "driver.log"
    _saved(t={"way": "local", "log": str(log)})
    driver = open_env(_spec("t", workspace), _role())
    await asyncio.wait_for(probe(driver), PATIENCE)
    await driver.close()

    module = sys.modules["fake_driver"]
    assert [(os.getpid(), "hmz-envdriver-fake")] == module.OPENED
    assert log.read_text().splitlines() == ["sweep t", "open t 2", "close t"]
    # Nothing of the driver's runs in a process of its own.
    assert not [
        one
        for one in psutil.Process().children(recursive=True)
        if "hmz.envdrivers" in " ".join(one.cmdline())
    ]
    # After hmz and what it depends on, never ahead of them.
    at = sys.path.index(str(user() / "fake"))
    assert _hmz_places.__file__ is not None
    assert at > sys.path.index(str(Path(_hmz_places.__file__).parents[3]))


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


async def test_a_driver_whose_sandbox_is_this_machine_works_here(
    workspace: Path, tmp_path: Path
) -> None:
    log = tmp_path / "driver.log"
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
    assert str(placement.driver) == "fake"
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
async def test_a_driver_whose_sandbox_is_an_exec_target_is_reached_over_an_anchor(
    workspace: Path, tmp_path: Path, way: str
) -> None:
    log = tmp_path / "driver.log"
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


async def test_a_home_a_driver_reads_a_workdir_under_is_where_it_works(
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
            "unfenced": True,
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
    # What its runtime says of its machines' fences, said where a session is placed there.
    assert placement.unfenced is True
    # Its mirror is kept with the machine, which took it away as it closed.
    shadow = placement.machine.anchor.shadow
    assert shadow is not None
    assert Path(shadow).is_relative_to(state() / "envs" / "mirrors")
    assert not Path(shadow).parent.exists()


async def test_a_runtime_short_of_what_a_role_asks_falls_back_down_its_list(
    workspace: Path, tmp_path: Path
) -> None:
    log = tmp_path / "driver.log"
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
    log = tmp_path / "driver.log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    (spec,) = parse_envs([f"box=fake@[log-it]{workspace}"])
    assert spec.provider == "[log-it]"
    driver = open_env(spec, _role())

    out = await asyncio.wait_for(_worked(driver), PATIENCE)
    await driver.close()

    assert out[0] == platform.system()
    # Opened as a saved runtime is, of none: what the address said, named "".
    assert log.read_text().splitlines() == ["sweep ", "open  2", "close "]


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


async def test_a_runtime_nobody_saved_is_refused(workspace: Path) -> None:
    from hmz.flows import EnvUnavailable

    with pytest.raises(EnvUnavailable, match="no fake runtime is saved as 'gone'"):
        open_env(
            EnvSpec("box", EnvDriverKind("fake"), "gone", PurePosixPath(workspace)),
            _role(),
        )


async def test_a_pool_acquires_each_machine_of_its_own_under_its_total(
    workspace: Path, tmp_path: Path
) -> None:
    log = tmp_path / "driver.log"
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
