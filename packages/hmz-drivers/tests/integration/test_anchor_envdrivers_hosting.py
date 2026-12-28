"""An env driver, imported into this process and called on a loop of its own there."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import subprocess
import sys
import threading
import warnings
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor.transport import Road, Target
from hmz.drivers.envdriving import hosting, loaded, named, sites
from hmz.envdrivers import OpenRequest
from hmz.flows import EnvError, EnvUnavailable, ResourceUnmet
from tests.support.daemon.placing import placed

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.drivers.envdriving.finding import Driver

#: A driver whose every call is written down, with the thread it was called on.
_MODULE = """
import asyncio
import os
import threading

from hmz.envdrivers import Check, Config, ResourceUnmet, Sandbox

MADE = []
CALLED = []
LOOPS = []


class ToyConfig(Config):
    cpus: int = 4
    way: str = "local"
    hang: float = 0.0


class Toy:
    config = ToyConfig

    def __init__(self):
        MADE.append(self)
        self.lock = asyncio.Lock()

    def _said(self, what):
        CALLED.append((what, threading.current_thread().name))

    async def open(self, config, req):
        self._said("open")
        # A lock of the driver's, held across loops would fail: it is always one loop's.
        async with self.lock:
            if config.hang:
                try:
                    await asyncio.sleep(config.hang)
                except asyncio.CancelledError:
                    self._said("given up")
                    if config.way == "stubborn":
                        return Sandbox(handle=req.name, target="local", workdir="/w")
                    raise
            if req.cpu_count > config.cpus:
                raise ResourceUnmet(f"{config.name} hands out {config.cpus} CPUs")
            req.progress and req.progress("up")
            target = "exec" if config.way == "bridge" else "local"
            return Sandbox(handle=req.name, target=target, workdir=req.workdir)

    async def close(self, sandbox):
        self._said(f"close {sandbox.handle}")

    async def check(self, config):
        LOOPS.append(asyncio.get_running_loop())
        if config.name == "broken":
            raise KeyError("nothing here")
        return Check(ok=True, message=str(os.getpid()))

    async def sweep(self, config):
        self._said("sweep")

    async def discover(self):
        return [ToyConfig(name="found")]

    async def exec(self, handle, argv, stdin, stdout, stderr):
        await stdout(handle.encode())
        return 0
"""


@pytest.fixture
def toy(tmp_path: Path) -> Iterator[Driver]:
    """A project's driver of a module of its own name, let go of with the test."""
    module = f"toy_{hashlib.sha256(str(tmp_path).encode()).hexdigest()[:12]}_driver"
    root = tmp_path / "toy"
    root.mkdir()
    (root / "hmz.toml").write_text(
        'format = "0"\ntype = "env-driver"\nid = "toy"\nname = "Toy"\n'
        f'[driver]\nobject = "{module}:Toy"\n'
    )
    (root / f"{module}.py").write_text(_MODULE)
    root = placed(root)
    found = named("toy")
    assert found is not None
    yield found
    loaded.forget()
    sys.modules.pop(module, None)
    if str(root) in sys.path:
        sys.path.remove(str(root))


@pytest.fixture
def host(toy: Driver) -> Iterator[hosting.Host]:
    """This process's host of the toy driver, let go of with the test.

    Made here rather than asked of `hosted`, which every unit test has stood in for.
    """
    made = hosting.Host(toy)
    yield made
    made.stop()


def _module(found: Driver) -> Any:
    return sys.modules[found.manifest.driver.module]


def _request(name: str = "box", cpus: int = 0) -> OpenRequest:
    return OpenRequest(name=name, machine="r", workdir="/w", cpu_count=cpus)


async def test_a_driver_is_imported_after_hmz_and_says_what_it_can(
    toy: Driver, host: hosting.Host
) -> None:
    assert await host.can() == frozenset({"sweep", "discover", "exec"})
    assert sys.path[-1] == str(toy.root)
    assert (await host.schema())["title"] == "ToyConfig"
    assert await host.discover() == [
        {"name": "found", "cpus": 4, "way": "local", "hang": 0.0}
    ]


async def test_a_runtime_is_read_as_the_drivers_config(
    toy: Driver, host: hosting.Host
) -> None:
    read_ = await host.validate({"name": "box", "cpus": 2})

    assert (read_["name"], read_["cpus"], read_["way"]) == ("box", 2, "local")
    with pytest.raises(EnvUnavailable, match="the runtime box cannot be read"):
        await host.validate({"name": "box", "cpus": "many"})


def test_every_call_is_carried_out_on_the_one_loop_however_it_is_asked(
    toy: Driver,
    host: hosting.Host,
) -> None:
    told: list[str] = []
    req = OpenRequest(name="box", machine="r", workdir="/w", progress=told.append)

    def opened() -> Any:
        return asyncio.run(host.open({"name": "r"}, req))

    done: list[Any] = []
    thread = threading.Thread(target=lambda: done.append(opened()))
    thread.start()
    thread.join()
    asyncio.run(host.close(done[0]))
    asyncio.run(host.open({"name": "r"}, _request("again")))

    called = _module(toy).CALLED
    assert [what for what, _ in called] == ["open", "close box", "open"]
    assert {where for _, where in called} == {"hmz-envdriver-toy"}
    assert told == ["up"]
    assert len(_module(toy).MADE) == 1


async def test_the_bridge_uses_the_hosts_package_from_an_unrelated_working_directory(
    tmp_path: Path,
    host: hosting.Host,
) -> None:
    box = await host.open({"name": "r", "way": "bridge"}, _request())

    # A controller need not share the daemon's data directory. Its working directory
    # must not supply Python modules, even one with Humanize's own name.
    (tmp_path / "hmz.py").touch()
    command = Road.to(Target.parse(box.target)).line(["true"])
    ran = await asyncio.to_thread(
        subprocess.run,
        command,
        cwd=tmp_path,
        env={**os.environ, "XDG_DATA_HOME": str(tmp_path / "other-data")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == box.handle.encode()
    # What the driver did not say of the machine is left unsaid.
    assert "resources" not in box.model_fields_set


async def test_what_the_driver_raises_reaches_the_caller_as_the_flow_apis_error(
    toy: Driver,
    host: hosting.Host,
) -> None:

    with pytest.raises(ResourceUnmet, match="r hands out 1 CPUs"):
        await host.open({"name": "r", "cpus": 1}, _request(cpus=2))
    with pytest.raises(EnvError, match="KeyError: 'nothing here'"):
        await host.check({"name": "broken"})
    said = await host.check({"name": "fine"})
    # Called in this very process.
    assert said.message == str(os.getpid())


async def test_an_open_given_up_cancels_the_drivers_own_coroutine(
    toy: Driver,
    host: hosting.Host,
) -> None:

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(host.open({"name": "r", "hang": 60}, _request()), 0.2)

    for _ in range(200):
        if ("given up", "hmz-envdriver-toy") in _module(toy).CALLED:
            break
        await asyncio.sleep(0.01)
    assert [what for what, _ in _module(toy).CALLED] == ["open", "given up"]


async def test_a_machine_that_came_up_after_its_open_was_given_up_is_closed(
    toy: Driver,
    host: hosting.Host,
) -> None:

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(
            host.open({"name": "r", "hang": 60, "way": "stubborn"}, _request()), 0.2
        )

    for _ in range(200):
        if ("close box", "hmz-envdriver-toy") in _module(toy).CALLED:
            break
        await asyncio.sleep(0.01)
    assert [what for what, _ in _module(toy).CALLED] == [
        "open",
        "given up",
        "close box",
    ]


async def test_a_driver_let_go_of_is_made_afresh_when_next_asked(
    toy: Driver, host: hosting.Host
) -> None:
    await host.check({"name": "r"})
    host.stop()
    await host.check({"name": "r"})

    assert len(_module(toy).MADE) == 2


async def test_a_call_made_as_the_driver_is_let_go_of_is_not_given_up_with_it(
    toy: Driver, host: hosting.Host
) -> None:
    await host.check({"name": "r"})
    (before,), busy, late = _module(toy).LOOPS, threading.Event(), threading.Event()
    # The loop let go of is held up, and gives up its calls only once another has begun.
    before.call_soon_threadsafe(lambda: (busy.set(), late.wait(10)))
    assert await asyncio.to_thread(busy.wait, 10)
    host.stop()
    opening = asyncio.create_task(
        host.open({"name": "r", "hang": 0.5}, _request("after"))
    )
    for _ in range(1000):
        if any(what == "open" for what, _ in _module(toy).CALLED):
            break
        await asyncio.sleep(0.01)
    late.set()

    assert (await opening).handle == "after"


async def test_a_driver_whose_module_is_imported_from_elsewhere_is_unavailable(
    toy: Driver,
) -> None:
    (toy.root / "hmz.toml").write_text(
        'format = "0"\ntype = "env-driver"\nid = "toy"\nname = "Toy"\n'
        '[driver]\nobject = "json:JSONDecoder"\n'
    )
    other = named("toy")
    assert other is not None

    with pytest.raises(
        EnvUnavailable, match="a module json is imported from elsewhere"
    ):
        await hosting.Host(other).can()


def test_a_driver_edited_after_it_loaded_is_called_as_it_was(
    toy: Driver, caplog: pytest.LogCaptureFixture
) -> None:
    first = loaded.loaded(toy)
    manifest = toy.root / "hmz.toml"
    manifest.write_text(manifest.read_text() + "# edited\n")
    os.utime(manifest, ns=(1, 1))

    with caplog.at_level(logging.WARNING):
        assert loaded.loaded(toy) is first
        assert loaded.loaded(toy) is first

    said = (
        f"the env driver toy ({toy.root.absolute()}) changed after it was loaded: it is "
        "called as it was until Humanize is restarted"
    )
    assert [one.getMessage() for one in caplog.records] == [said]


#: What the toy's runtimes declare of their machines, by `way`: an answer, or a failure -- an
#: exception, an answer that is no boolean, a declaration made as a coroutine.
_DECLARES = """


async def _later():
    return True


def _unfenced(self, config):
    if config.way == "raise":
        raise KeyError("nothing here")
    if config.way == "async":
        return _later()
    return {"none": True, "some": False, "one": 1}.get(config.way)


Toy.unfenced = _unfenced
"""


@pytest.mark.parametrize(
    ("declares", "way", "said"),
    [
        (True, "none", True),
        (True, "some", False),
        (True, "raise", None),
        (True, "one", None),
        (True, "async", None),
        (False, "none", None),
    ],
)
def test_what_a_driver_declares_of_its_machines_is_nothing_where_that_fails(
    toy: Driver, declares: bool, way: str, said: bool | None
) -> None:
    module = toy.root / f"{toy.manifest.driver.module}.py"
    module.write_text(_MODULE + (_DECLARES if declares else ""))
    host = hosting.Host(toy)
    try:
        with warnings.catch_warnings(record=True) as warned:
            warnings.simplefilter("always")
            assert host.unfenced({"name": "r", "way": way}) is said
        # A declaration made as a coroutine is closed unrun, not left unawaited. Only that
        # warning is its subject's: a file or a coroutine another test left is collected, and
        # warned of, wherever the next collection is, here included.
        assert [
            str(one.message)
            for one in warned
            if "was never awaited" in str(one.message)
        ] == []
    finally:
        host.stop()


async def test_a_driver_whose_dependencies_are_not_installed_declares_nothing_till_they_are(
    toy: Driver, monkeypatch: pytest.MonkeyPatch
) -> None:
    (toy.root / f"{toy.manifest.driver.module}.py").write_text(_MODULE + _DECLARES)
    manifest = toy.root / "hmz.toml"
    manifest.write_text(
        manifest.read_text().replace(
            "[driver]", 'dependencies = ["toy-needs"]\n[driver]'
        )
    )
    needing = named("toy")
    assert needing is not None
    installed: list[str] = []

    def prepared(driver: Driver) -> Path | None:
        at = sites.site(driver)
        assert at is not None
        at.mkdir(parents=True)
        installed.append(driver.id)
        return at

    monkeypatch.setattr(hosting, "prepared", prepared)
    host = hosting.Host(needing)
    try:
        # Asking installs nothing, and makes nothing.
        assert host.unfenced({"name": "r", "way": "none"}) is None
        assert installed == []
        # What a call of the driver needs installs them, and the driver then declares.
        await host.check({"name": "r"})
        assert installed == ["toy"]
        assert host.unfenced({"name": "r", "way": "none"}) is True
    finally:
        host.stop()


def test_what_is_no_env_driver_is_refused(toy: Driver) -> None:
    module = toy.manifest.driver.module
    (toy.root / f"{module}.py").write_text("class Toy:\n    pass\n")

    with pytest.raises(ValueError, match="is no env driver"):
        loaded.made(toy)
