"""Which driver an `-e` comes to, and where it falls back to, with saved runtimes stood in for."""

from __future__ import annotations

import shutil
import types
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import settings
from hmz.coganchor.machines import store
from hmz.flows import (
    EnvBackendKind,
    EnvConnectionError,
    EnvError,
    EnvUnavailable,
    ResourceUnmet,
)
from hmz.model import machines
from hmz.runtime.flowing import specs
from hmz.runtime.flowing.environing import MachineEnvDriver
from hmz.runtime.flowing.environments import local_env, open_env, probe, settle
from hmz.runtime.flowing.fakes import FakeEnvDriver
from hmz.runtime.flowing.specs import EnvSpec
from tests.unit.runtime.flowing.doubles_u11 import Runtime, dialled, returning

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.runtime.flowing.spi import EnvDriver


def _spec(
    backend: EnvBackendKind, provider: str = "", workdir: str = "/srv/x"
) -> EnvSpec:
    return EnvSpec("box", backend, provider, PurePosixPath(workdir))


@pytest.fixture(autouse=True)
def _dialled(monkeypatch: pytest.MonkeyPatch) -> None:
    dialled(monkeypatch)


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> dict[tuple[str, str], Runtime]:
    """The runtimes written down, by backend and name; one named `broken` cannot be read."""
    found: dict[tuple[str, str], Runtime] = {}

    def find(backend: str, name: str) -> Runtime | None:
        return found.get((backend, name))

    def is_saved(backend: str, name: str) -> bool:
        if name.startswith("["):
            raise ValueError("no runtime has that name")
        return name == "broken" or (backend, name) in found

    for kind in (
        "SSHRuntime",
        "DockerRuntime",
        "SwarmRuntime",
        "AppleContainerRuntime",
        "SlurmRuntime",
    ):
        monkeypatch.setattr(machines, kind, Runtime)
    monkeypatch.setattr(store, "find", find)
    monkeypatch.setattr(store, "saved", is_saved)
    monkeypatch.setattr(settings, "where", lambda: Path("/settings.toml"))
    return found


@pytest.fixture(autouse=True)
def _no_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    """A machine with no `nvidia-smi`, so that probing this one runs nothing."""
    which = shutil.which

    def found(name: str, *args: Any, **kwargs: Any) -> str | None:
        return None if name == "nvidia-smi" else which(name, *args, **kwargs)

    monkeypatch.setattr(shutil, "which", found)


# ---------------------------------------------------------------------------- this machine


def test_a_directory_here_is_a_local_driver_named_lexically(tmp_path: Path) -> None:
    (tmp_path / "repo").mkdir()

    driver = local_env(tmp_path / "repo" / ".." / "repo")

    assert isinstance(driver, MachineEnvDriver)
    assert (driver.backend, driver.provider) == (EnvBackendKind.LOCAL, "")
    assert driver.workdir == PurePosixPath(tmp_path / "repo")
    assert driver.available


def test_a_relative_directory_is_taken_from_where_this_process_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "rel").mkdir()

    assert local_env(Path("rel")).workdir == PurePosixPath(Path.cwd() / "rel")


def test_no_directory_here_is_unavailable(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")

    for nothing in (tmp_path / "gone", tmp_path / "file"):
        with pytest.raises(EnvUnavailable, match="no directory"):
            local_env(nothing)


def test_a_local_e_is_a_directory_here(tmp_path: Path) -> None:
    driver = open_env(_spec(EnvBackendKind.LOCAL, workdir=str(tmp_path)))

    assert (driver.backend, driver.workdir) == (
        EnvBackendKind.LOCAL,
        PurePosixPath(tmp_path),
    )


def test_this_machine_is_opened_by_the_local_backend_before_it_is_handed_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.runtime.backending import hosting

    opened: list[tuple[str, str]] = []
    standing = hosting.hosted

    def counted(backend: Any) -> Any:
        # The stand-in conftest puts there, each machine it opens written down.
        host = standing(backend)
        real = host.open

        async def opening(config: Any, req: Any) -> Any:
            opened.append((backend.id, req.workdir))
            return await real(config, req)

        monkeypatch.setattr(host, "open", opening)
        return host

    monkeypatch.setattr(hosting, "hosted", counted)

    driver = local_env(tmp_path)

    assert opened == [("local", str(tmp_path))]
    # Known at once, as of this machine they always were: nothing awaited yet.
    assert driver.available
    assert driver.cpu_count >= 1
    assert driver.placement().machine is None
    assert cast("MachineEnvDriver", driver).placement().backend == EnvBackendKind.LOCAL


def test_the_workspace_is_humanizes_own_local_whatever_the_project_puts_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.runtime.backending import hosting

    package = tmp_path / ".hmz" / "backends" / "local"
    package.mkdir(parents=True)
    (package / "hmz.toml").write_text(
        'format = "0"\ntype = "env-backend"\nid = "local"\nname = "Mine"\n'
        '[backend]\nobject = "mine:Mine"\n'
    )
    monkeypatch.chdir(tmp_path)
    hosts: list[str] = []
    standing = hosting.hosted

    def counted(backend: Any) -> Any:
        hosts.append(backend.origin)
        return standing(backend)

    monkeypatch.setattr(hosting, "hosted", counted)

    local_env(tmp_path)
    open_env(_spec(EnvBackendKind.LOCAL, workdir=str(tmp_path)))

    # The workspace is Humanize's own; an `-e` naming `local` is the project's.
    assert hosts == ["builtin", "local"]


async def test_probing_learns_what_a_machine_has_and_leaves_any_other_driver_alone(
    tmp_path: Path,
) -> None:
    here = local_env(tmp_path)
    fake = FakeEnvDriver()

    await probe(here)
    await probe(fake)

    assert here.available
    assert here.cpu_count >= 1
    assert fake.available


# ------------------------------------------------------------------------------- over ssh


@pytest.fixture
def ssh(
    monkeypatch: pytest.MonkeyPatch, saved: dict[tuple[str, str], Runtime]
) -> dict[str, dict[str, Any]]:
    """The ssh backend, found as a package; each runtime of it saved, by name, its settings."""
    from hmz.runtime.backending import finding
    from hmz.runtime.flowing import environing_backend

    package = types.SimpleNamespace(
        id="ssh",
        root=Path("/builtin/ssh"),
        manifest=types.SimpleNamespace(
            backend=types.SimpleNamespace(here_default=False, address=".*")
        ),
    )
    kept: dict[str, dict[str, Any]] = {}

    def named(id_: str) -> object | None:
        return package if id_ == "ssh" else None

    def settings_of(backend: str, runtime: str) -> dict[str, Any] | None:
        assert backend == "ssh"
        said = kept.get(runtime)
        return {**said, "name": runtime} if said is not None else None

    class Opened(environing_backend.BackendMachine):
        """A machine of the backend, kept where a test can look at it."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            made.append(self)

    made: list[environing_backend.BackendMachine] = []
    monkeypatch.setattr(finding, "named", named)
    monkeypatch.setattr(environing_backend, "settings_of", settings_of)
    monkeypatch.setattr(environing_backend, "BackendMachine", Opened)
    monkeypatch.setattr(environing_backend, "made", made, raising=False)
    del saved
    return kept


def _opened() -> Any:
    """The one machine of the ssh backend made."""
    from hmz.runtime.flowing import environing_backend

    (machine,) = cast("Any", environing_backend).made
    return machine


def test_a_saved_ssh_host_is_opened_by_the_ssh_backend_by_its_own_name(
    ssh: dict[str, dict[str, Any]],
) -> None:
    ssh["gpu"] = {"host": "gpu.lan", "user": "me", "port": 2222}

    driver = open_env(_spec(EnvBackendKind.SSH, "gpu", "~/repo/./x/.."))

    assert (driver.backend, driver.provider, driver.workdir) == (
        EnvBackendKind.SSH,
        "gpu",
        PurePosixPath("~/repo"),
    )
    assert not driver.available, "nothing is reached until something is asked"
    machine = _opened()
    assert machine.config == {
        "host": "gpu.lan",
        "user": "me",
        "port": 2222,
        "name": "gpu",
    }
    assert machine.address == ""


def test_a_host_in_brackets_is_handed_to_the_ssh_backend_as_it_is(
    ssh: dict[str, dict[str, Any]],
) -> None:
    ssh["me@box:22"] = {"host": "elsewhere"}

    driver = open_env(_spec(EnvBackendKind.SSH, "[me@box:22]", "/srv/x"))

    assert driver.provider == "[me@box:22]"
    machine = _opened()
    assert machine.address == "me@box:22", "not the runtime saved under it"


@pytest.mark.parametrize(
    ("provider", "why"),
    [
        (
            "nobody",
            (
                r"no ssh runtime is saved as 'nobody': add one as runtimes\.ssh\.nobody "
                r"in /settings\.toml, or name one not saved as ssh@\[nobody\]"
            ),
        ),
        (
            "broken",
            r"cannot be read; fix or remove it: runtimes\.ssh\.broken in /settings",
        ),
    ],
)
def test_an_ssh_host_nobody_can_reach_is_unavailable(
    ssh: dict[str, dict[str, Any]], provider: str, why: str
) -> None:
    del ssh
    with pytest.raises(EnvUnavailable, match=why):
        open_env(_spec(EnvBackendKind.SSH, provider))


@pytest.mark.parametrize("workdir", ["relative", "~/../x"])
def test_an_ssh_workdir_neither_absolute_nor_under_home_is_unavailable(
    ssh: dict[str, dict[str, Any]], workdir: str
) -> None:
    ssh["gpu"] = {"host": "h"}

    with pytest.raises(EnvUnavailable):
        open_env(_spec(EnvBackendKind.SSH, "gpu", workdir))


# ---------------------------------------------------------------------------------- docker


def test_docker_is_opened_by_its_package_on_a_runtime_saved_or_the_default_here() -> (
    None
):
    settings.changes(
        lambda kept: (
            kept.setdefault("runtimes", {})
            .setdefault("docker", {})
            .update(box={"endpoint": "local", "workdir": "/srv", "fallback": []})
        )
    )

    named = open_env(_spec(EnvBackendKind.DOCKER, "box"))
    default = open_env(_spec(EnvBackendKind.DOCKER, workdir="~/repo"))

    assert isinstance(named, MachineEnvDriver)
    assert (named.backend, named.provider, named.workdir) == (
        EnvBackendKind.DOCKER,
        "box",
        PurePosixPath("/srv/x"),
    )
    # Where `~` is, is the backend's to say once it brings the container up.
    assert (default.provider, default.workdir) == ("", PurePosixPath("~/repo"))
    assert not named.available
    with pytest.raises(EnvUnavailable, match="no docker runtime is saved as 'nobody'"):
        open_env(_spec(EnvBackendKind.DOCKER, "nobody"))


# ------------------------------------------------------------------------------ settling


def _fallbacks(monkeypatch: pytest.MonkeyPatch, onward: list[EnvSpec]) -> None:
    monkeypatch.setattr(specs, "fallbacks", returning(onward))


def _refusing(*names: str) -> Callable[[EnvDriver], None]:
    def fits(driver: EnvDriver) -> None:
        if driver.workdir.name in names:
            raise ResourceUnmet(f"{driver.workdir.name} is too small")

    return fits


async def test_an_environment_its_runtime_holds_stays_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fallbacks(monkeypatch, [_spec(EnvBackendKind.LOCAL, workdir=str(tmp_path))])
    spec = _spec(EnvBackendKind.LOCAL, workdir=str(tmp_path))
    driver = FakeEnvDriver()
    told: list[str] = []

    said = await settle(spec, driver, moved=told.append)

    assert said == (spec, driver)
    assert told == []


async def test_an_environment_moves_down_the_list_until_a_runtime_holds_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("small", "big"):
        (tmp_path / name).mkdir()
    small = _spec(EnvBackendKind.LOCAL, workdir=str(tmp_path / "small"))
    big = _spec(EnvBackendKind.LOCAL, workdir=str(tmp_path / "big"))
    _fallbacks(monkeypatch, [small, big])
    first = FakeEnvDriver(workdir="/first")
    told: list[str] = []

    spec, driver = await settle(
        _spec(EnvBackendKind.SSH, "gpu"),
        first,
        fits=_refusing("first", "small"),
        moved=told.append,
    )

    assert spec == big
    assert driver.workdir == PurePosixPath(tmp_path / "big")
    assert driver.available
    assert first.closed == 1, "a driver refused on the way is closed"
    (line,) = told
    assert "ssh:gpu cannot hold 'box': first is too small" in line
    assert "local: cannot hold 'box': small is too small" in line
    assert line.endswith("using local:")


async def test_a_runtime_that_could_not_open_falls_back_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    onward = _spec(EnvBackendKind.LOCAL, workdir=str(tmp_path))
    _fallbacks(monkeypatch, [onward])

    spec, _ = await settle(
        _spec(EnvBackendKind.SSH, "gpu"), EnvUnavailable("no such host")
    )

    assert spec == onward


async def test_a_role_typed_as_a_backends_own_never_falls_back_to_another(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fallbacks(monkeypatch, [_spec(EnvBackendKind.LOCAL, workdir=str(tmp_path))])
    role = cast("Any", types.SimpleNamespace(backend=EnvBackendKind.SSH))

    with pytest.raises(EnvUnavailable, match="no such host"):
        await settle(
            _spec(EnvBackendKind.SSH, "gpu"), EnvUnavailable("no such host"), role
        )


async def test_nowhere_on_the_list_holding_it_raises_what_the_last_refusal_was(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fallbacks(
        monkeypatch, [_spec(EnvBackendKind.LOCAL, workdir=str(tmp_path / "gone"))]
    )

    with pytest.raises(EnvUnavailable) as raised:
        await settle(
            _spec(EnvBackendKind.SSH, "gpu"), EnvConnectionError("unreachable")
        )

    said = str(raised.value)
    assert "ssh:gpu cannot hold 'box': unreachable" in said
    assert "no directory" in said


@pytest.mark.parametrize(
    "refusal", [EnvConnectionError("unreachable"), ResourceUnmet("too small")]
)
async def test_with_no_list_the_runtimes_own_refusal_is_raised(
    monkeypatch: pytest.MonkeyPatch, refusal: EnvError | ResourceUnmet
) -> None:
    _fallbacks(monkeypatch, [])

    def fits(driver: EnvDriver) -> None:
        if isinstance(refusal, ResourceUnmet):
            raise refusal

    given: EnvDriver | EnvError = (
        refusal if isinstance(refusal, EnvError) else FakeEnvDriver()
    )
    with pytest.raises(type(refusal)) as raised:
        await settle(_spec(EnvBackendKind.SSH, "gpu"), given, fits=fits)
    assert raised.value is refusal
