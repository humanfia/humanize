"""The environment drivers: one :class:`~hmz.runtime.flowing.spi.EnvDriver` per driver.

:func:`open_env` makes the driver for an `-e`, and :func:`local_env` the one for the workspace
a run was started in, which is what fills a `LocalEnv` role. Both are
:class:`~hmz.runtime.flowing.environing.MachineEnvDriver` over a machine an env driver
package opens (:mod:`.environing_driver`) -- this machine, a host reached with ssh, a
container of its own on a docker daemon, a docker swarm's task, an Apple container of its own
on this Mac and the node of a Slurm job of its own among them -- and all serve every
environment capability. Which one an `-e` gets is its driver's: the env driver package that
id is answered by (:mod:`hmz.runtime.envdriving.finding`), Humanize's own among them; the run's
own workspace is always Humanize's own `local`.

None touches the network: an ssh host is reached, and a container started, a swarm's service
created, a Slurm job submitted or a package's machine opened, the first time something is
asked of it, and :func:`probe` is how to ask before anything else -- which the ways in do for every
environment a run is given, so that `available` and the resources a machine has are known,
and a container has taken its share of its runtime, before a flow's requirements are checked
against them. :func:`settle` is that probe for an environment an `-e` named, moving it down
the fallback list of the runtime it named where that runtime cannot hold it.

What a driver derives lives under `envs/` in Humanize's home on its machine;
:mod:`hmz.runtime.flowing.environing` says how, and why there.
"""

from __future__ import annotations

import asyncio
import contextlib
import posixpath
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from hmz.flows import EnvDriverKind, EnvError, EnvUnavailable, ResourceUnmet

from .environing import MachineEnvDriver, tidy_workdir

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.runtime.envdriving.finding import Driver

    from .declaring import EnvRole
    from .specs import EnvSpec
    from .spi import EnvDriver

__all__ = [
    "MachineEnvDriver",
    "afar",
    "candidates",
    "here",
    "local_env",
    "open_env",
    "probe",
    "rooted",
    "settle",
    "unfenced",
]


def open_env(spec: EnvSpec, role: EnvRole | None = None) -> EnvDriver:
    """Makes the driver for one `-e`.

    Connects lazily: nothing here blocks on the network, and an unreachable machine is a
    driver whose `available` is False. An env driver package the driver's id is answered by
    opens it, on the runtime `runtimes.<driver>.<provider>` keeps, or with its defaults for
    none; an id no package answers is no driver. A container is started traced -- able to
    borrow the descriptors of the agents run in it -- since a harness may be put there to
    supervise them wherever a flow asks it to be.

    Args:
      spec: The environment: `local/abs/path` for a directory here; `ssh@name/abs/path` or
        `ssh@name/~/path` for one on the host a saved ssh runtime names, and
        `ssh@[user@host:port]/...` -- or an alias of the ssh config in the brackets -- on
        one nobody saved, as any driver whose package takes an address does;
        `docker@name/abs/path` for a container of its own on the daemon a saved docker
        runtime names, `docker/...` on docker's default here;
        `swarm@name/abs/path` for a task of its own on the swarm a saved swarm runtime names,
        `swarm/...` on the swarm this machine manages; or `apple-container@name/abs/path` for
        an Apple container of its own on this Mac, as a saved runtime of that driver shares
        it out, `apple-container/...` with nothing saved; or `slurm@name/abs/path` for a job
        of its own on the Slurm cluster this machine submits to, as a saved Slurm runtime asks
        for one, `slurm/...` with the cluster's defaults.
      role: What the environment is for, as its flow declares it: a container is started
        from its image and given its resources. None asks for nothing.

    Returns:
      A driver serving every environment capability.

    Raises:
      EnvUnavailable: If the workdir is known not to exist -- which for this machine is
        looked at now -- the host is no ssh destination, no docker, swarm, Apple container,
        Slurm or package's runtime is written down under that name, or no driver has that
        id.
    """
    found = _package(str(spec.driver))
    if found is not None:
        if _own_local(found):
            # A directory here, as the run's own workspace is: one place, opened one way.
            return _here_env(Path(spec.workdir).expanduser(), found)
        return _driver_env(spec, role, found)
    from hmz.runtime.envdriving.finding import project

    if sources := project("env-driver", spec.driver):
        raise EnvUnavailable(sources[0].why)
    raise EnvUnavailable(f"there is no env driver {spec.driver}")


def here(spec: EnvSpec) -> bool:
    """Whether an `-e` names a directory on this machine, and nothing else whatever it meets.

    Humanize's own `local` driver -- never a nearer one under its id, which may bring a machine
    up anywhere -- on a runtime that falls back to nothing: what :func:`open_env` opens here at
    once, and what :func:`settle` never moves elsewhere. So it is known before anything is
    opened where an agent working in it is put, which is what an admission decides by
    (:meth:`hmz.runtime.runner.Runner.unheld`).

    Args:
      spec: The environment, as `-e` gave it.
    """
    from .specs import fallbacks

    found = _package(str(spec.driver))
    return found is not None and _own_local(found) and not fallbacks(spec)


def afar(spec: EnvSpec, role: EnvRole | None = None, *, falling: bool = True) -> bool:
    """Whether an `-e` names places on other machines only, whatever it meets.

    Every runtime it may be brought up on (:func:`candidates`) is one of Humanize's own
    drivers other than `local` -- a machine reached over ssh, a container, a cluster's node --
    or one whose driver declares what its machines can fence (:func:`unfenced`), which
    promises that none of its sandboxes is this machine. What else an `-e` names may be
    anywhere, this machine among them, at a directory known only once it is opened: what an
    admission cannot ask of before then (:meth:`hmz.runtime.runner.Runner.unheld`).

    Args:
      spec: The environment, as `-e` gave it.
      role: What the environment is for, whose driver it never falls back off.
      falling: Whether it may fall back to another runtime; a chat's never does.
    """
    return all(
        _elsewhere(one) for one in (candidates(spec, role) if falling else [spec])
    )


def rooted(workdir: PurePosixPath | str) -> bool:
    """Whether a workdir on another machine is `/`, or may be.

    `/` as a fence drawn around it takes it, `.` and `..` taken out; or exactly `~`, the home
    of a machine not known yet, which may be `/`.
    """
    said = posixpath.normpath(str(workdir))
    return said == "~" or not said.strip("/")


def _elsewhere(spec: EnvSpec) -> bool:
    """Whether the one runtime an `-e` names is on other machines only, fallbacks aside."""
    found = _package(str(spec.driver))
    if found is None:
        return False
    if found.origin == "builtin":
        return found.id != EnvDriverKind.LOCAL
    return unfenced(spec) is not None


def candidates(spec: EnvSpec, role: EnvRole | None = None) -> list[EnvSpec]:
    """Every runtime an environment an `-e` names may be brought up on, in the order tried.

    The runtime the `-e` names, then each of its fallback list (:func:`~.specs.fallbacks`)
    -- what :func:`settle` moves it to, in turn, where one cannot hold it -- but never onto
    another driver for a role typed as one driver's own.

    Args:
      spec: The environment, as `-e` gave it.
      role: What the environment is for.
    """
    from .specs import fallbacks

    onward = fallbacks(spec)
    if role is not None and role.driver is not None:
        onward = [one for one in onward if one.driver == role.driver]
    return [spec, *onward]


def unfenced(spec: EnvSpec) -> bool | None:
    """What the runtime an `-e` names declares of its machines: True, none of them can fence.

    As its driver declares it (:class:`~hmz.envdrivers.CanDeclareUnfenced`), asked before
    anything is brought up or installed: None for one of Humanize's own drivers, which
    declare nothing, a machine named in brackets (whose runtime its driver reads only as it
    is opened), a runtime not written down, and a driver that declares nothing.

    Args:
      spec: The environment, as `-e` gave it.
    """
    from hmz.runtime.envdriving.hosting import hosted

    from .environing_driver import settings_of

    found = _package(str(spec.driver))
    if found is None or found.origin == "builtin" or spec.provider.startswith("["):
        return None
    config = settings_of(found.id, spec.provider)
    return None if config is None else hosted(found).unfenced(config)


def _own_local(found: Driver) -> bool:
    """Whether a driver package is Humanize's own `local`: this machine, worked in directly."""
    return found.id == EnvDriverKind.LOCAL and found.origin == "builtin"


def _package(driver: str) -> Driver | None:
    """The env driver package an id is answered by, or None for one none is.

    Raises nothing: a place that cannot be searched holds none.
    """
    from hmz.runtime.envdriving.finding import named

    try:
        return named(driver)
    except OSError:
        return None


def _driver_env(spec: EnvSpec, role: EnvRole | None, found: Driver) -> EnvDriver:
    """The driver for a machine an env driver package opens, on the runtime an `-e` names.

    A provider in brackets is a machine nobody saved a runtime for, which the driver is
    asked to read as one (:class:`~hmz.envdrivers.CanAddress`) once it is first opened.

    Raises:
      EnvUnavailable: If no runtime of that driver is written down under that name.
    """
    from .environing_driver import DriverMachine, settings_of

    workdir = tidy_workdir(spec.workdir)
    address = spec.provider.removeprefix("[").removesuffix("]")
    if address != spec.provider:
        machine = DriverMachine(
            found,
            spec.provider,
            {"name": ""},
            workdir,
            role=role,
            named=spec.role,
            address=address,
        )
        return MachineEnvDriver(machine, workdir)
    config = settings_of(found.id, spec.provider)
    if config is None:
        if _unreadable(spec.provider, found.id):
            raise EnvUnavailable(
                f"the {found.id} runtime {spec.provider!r} cannot be read; fix or "
                f"remove it: {_kept(found.id, spec.provider)}"
            )
        said = found.manifest.driver
        otherwise = (
            f", or name none for the driver's defaults, as {found.id}/<workdir>"
            if said.here_default
            else ""
        )
        unsaved = (
            f", or name one not saved as {found.id}@[{spec.provider}]"
            if said.address is not None
            else ""
        )
        raise EnvUnavailable(
            f"no {found.id} runtime is saved as {spec.provider!r}: add one as "
            f"{_kept(found.id, spec.provider)}{otherwise}{unsaved}"
        )
    machine = DriverMachine(
        found, spec.provider, config, workdir, role=role, named=spec.role
    )
    return MachineEnvDriver(machine, workdir)


def _kept(driver: str, name: str) -> str:
    """Where the runtime of that name is written down, as somebody correcting it finds it."""
    from hmz.daemon._internal import settings

    return f"runtimes.{driver}.{name} in {settings.where()}"


def _unreadable(name: str, driver: str) -> bool:
    """Whether something is written down as the runtime of that name, and cannot be read.

    Which is not a name to hand `ssh` instead: whatever it would reach is not what was written
    down, and a run on it would be a run somewhere nobody meant.
    """
    from hmz.coganchor.machines import store

    try:
        return store.saved(driver, name)
    except ValueError:
        return False  # a name no runtime may have, which is a host


def local_env(workdir: Path) -> EnvDriver:
    """Makes the driver for a directory on this machine: what fills a `LocalEnv` role.

    A machine of Humanize's own `local` env driver -- never one a nearer place has under
    that id -- opened as every driver's is, the driver imported into this process, and
    opened now, before it is handed back: what it has and whether its directory is there are
    known at once, as of this machine they always are, and everything done there is then
    done directly, through no anchor. Opening blocks; a caller on a loop calls it off the loop.

    Args:
      workdir: The directory, which is the workspace a run was started in; a relative one
        is taken from where this process is.

    Returns:
      A driver serving every environment capability.

    Raises:
      EnvUnavailable: If there is no directory there, or no `local` env driver.
    """
    return _here_env(workdir, _builtin_local())


def _builtin_local() -> Driver | None:
    """Humanize's own `local` driver, whatever a nearer place has under its id.

    Never one a project, the user or a flowverse put there: a run's workspace is opened
    whether or not anything names it, and what opens it is Humanize's, as before there were
    drivers. Another `local` is what an `-e` naming it opens.
    """
    from hmz.runtime.envdriving.finding import drivers

    try:
        found = drivers()
    except OSError:
        return None
    return next(
        (one for one in (*found.drivers, *found.shadowed) if _own_local(one)),
        None,
    )


def _here_env(workdir: Path, found: Driver | None) -> EnvDriver:
    """The driver for a directory on this machine, opened by Humanize's `local` driver.

    Raises:
      EnvUnavailable: If there is no directory there, or no such driver.
    """
    from .environing_driver import DriverMachine, settings_of

    # Lexically, as `os.path.abspath` does: a workspace reached through a link keeps the
    # name it was given, and is one place however many `..` it was written with.
    at = PurePosixPath(posixpath.normpath(workdir.expanduser().absolute()))
    if not Path(at).is_dir():
        raise EnvUnavailable(f"there is no directory {at} on this machine")
    if found is None:
        raise EnvUnavailable(
            "there is no env driver local: Humanize's own is missing from its install"
        )
    machine = DriverMachine(found, "", settings_of(found.id, "") or {}, at)
    machine.open_now()
    return MachineEnvDriver(machine, at, seen=True)


async def probe(driver: EnvDriver) -> None:
    """Reaches an environment's machine, learns what it has, and checks its workdir is there.

    For this machine that is asking for its GPUs off the loop; for an ssh host it is
    connecting, which is otherwise done by the first thing asked of it. Cheap after the first
    time. A driver that is not one of these is left as it is.

    Args:
      driver: The environment.

    Raises:
      EnvUnavailable: If there is no such machine, or no such workdir on it.
      EnvConnectionError: If the machine could not be reached.
    """
    if isinstance(driver, MachineEnvDriver):
        await driver.probe()


def _fits(_driver: EnvDriver) -> None:
    """Holds every environment: what :func:`settle` asks where nobody said otherwise."""


async def settle(
    spec: EnvSpec,
    driver: EnvDriver | EnvError,
    role: EnvRole | None = None,
    *,
    fits: Callable[[EnvDriver], None] = _fits,
    moved: Callable[[str], None] | None = None,
) -> tuple[EnvSpec, EnvDriver]:
    """Probes the environment an `-e` named, falling back where its runtime cannot hold it.

    A runtime cannot hold an environment it cannot be reached for, whose workdir it has not
    got, or that it has not got what the role asks left to hand out for -- its container
    limit among that -- and one `fits` refuses. Where the runtime the `-e` named has a
    fallback list, the environment is moved to each runtime of it in turn until one holds it,
    every driver refused on the way being closed; a runtime fallen back to is never walked on
    down its own list.

    Args:
      spec: The environment, as `-e` gave it.
      driver: The driver :func:`open_env` made for it, not yet probed -- or why it could not
        make one, which is that runtime's refusal.
      role: What the environment is for, which a driver made for a runtime fallen back to is
        made for as well.
      fits: What else is asked of a driver once it is probed: the role's declared resources,
        held against what its machine has, raising `ResourceUnmet` for one short of them.
      moved: What is told, in a line, that the environment was moved and why -- once it has
        been, and never where the runtime named held it.

    Returns:
      The spec of the runtime that holds it and its driver, probed: `spec` and `driver`
      themselves where nothing moved.

    Raises:
      EnvError: Why the runtime named could not hold it, where it has no fallback list; and
        where every runtime of its list could not either, of the kind the last refusal was,
        naming every runtime tried and why.
      ResourceUnmet: Likewise.
    """
    onward = candidates(spec, role)[1:]
    refused: list[str] = []
    last: EnvError | ResourceUnmet | None = None
    for at, said in enumerate((spec, *onward)):
        opened: EnvDriver | None = None
        try:
            opened = open_env(said, role) if at else _driven(driver)
            await probe(opened)
            fits(opened)
        except (EnvError, ResourceUnmet) as why:
            if not onward:
                raise
            refused.append(f"{_runtime(said)} cannot hold {spec.role!r}: {why}")
            last = why
            if opened is not None:
                with contextlib.suppress(Exception):
                    await opened.close()
            continue
        except BaseException:
            # Stopped, or refused for what is no runtime's fault, partway down the list: a
            # driver fallen back to is nobody else's to close, since nobody else has it.
            if at and opened is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(opened.close())
            raise
        if refused and moved is not None:
            moved(f"{'; '.join(refused)}; using {_runtime(said)}")
        return said, opened
    if last is None:  # pragma: no cover -- the loop tries `spec` at the least
        raise AssertionError(spec)
    raise type(last)("; ".join(refused)) from last


def _driven(driver: EnvDriver | EnvError) -> EnvDriver:
    """The driver an `-e` was opened as, or the refusal opening it was, raised."""
    if isinstance(driver, EnvError):
        raise driver
    return driver


def _runtime(spec: EnvSpec) -> str:
    """The runtime an environment is put on, as a fallback list names one."""
    return f"{spec.driver}:{spec.provider}"
