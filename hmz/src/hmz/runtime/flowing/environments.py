"""The environment drivers: one :class:`~hmz.runtime.flowing.spi.EnvDriver` per backend.

:func:`open_env` makes the driver for an `-e`, and :func:`local_env` the one for the workspace
a run was started in, which is what fills a `LocalEnv` role. Both are
:class:`~hmz.runtime.flowing.environing.MachineEnvDriver`, over this machine, over a host
reached with ssh, over a container of its own on a docker daemon, over one a docker swarm
placed on whichever of its nodes had room, over an Apple container of its own on this Mac,
over the node of a job of its own on a Slurm cluster, or over a machine an env backend package
opens (:mod:`.environing_backend`), and all serve every environment capability. Which one an
`-e` gets is its backend's: the env backend package that id is answered by
(:mod:`hmz.runtime.backending.finding`) where there is one -- `local`, this machine, among
them, which is what a run's own workspace is on too -- and otherwise the one Humanize opens
itself, one line of :data:`_LEGACY` apiece until each is a package of its own.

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

from hmz.flows import EnvBackendKind, EnvError, EnvUnavailable, ResourceUnmet
from hmz.model import machines

from .environing import MachineEnvDriver, tidy_workdir

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.runtime.backending.finding import Backend

    from .declaring import EnvRole
    from .specs import EnvSpec
    from .spi import EnvDriver

__all__ = ["MachineEnvDriver", "local_env", "open_env", "probe", "settle"]


def open_env(spec: EnvSpec, role: EnvRole | None = None) -> EnvDriver:
    """Makes the driver for one `-e`.

    Connects lazily: nothing here blocks on the network, and an unreachable machine is a
    driver whose `available` is False. An env backend package the backend's id is answered by
    opens it, on the runtime `runtimes.<backend>.<provider>` keeps, or with its defaults for
    none; any other id is one of Humanize's own. A container is started traced -- able to borrow the
    descriptors of the agents run in it -- since a harness may be put there to supervise
    them wherever a flow asks it to be.

    Args:
      spec: The environment: `local/abs/path` for a directory here; `ssh@name/abs/path` or
        `ssh@name/~/path` for one on the host a saved ssh runtime names, and
        `ssh@[user@host:port]/...` -- or an alias of the ssh config in the brackets -- on
        one nobody saved; `docker@name/abs/path` for a container of its own on the daemon a
        saved docker runtime names, `docker/...` on docker's default here;
        `swarm@name/abs/path` for a task of its own on the swarm a saved swarm runtime names,
        `swarm/...` on the swarm this machine manages; or `apple-container@name/abs/path` for
        an Apple container of its own on this Mac, as a saved runtime of that backend shares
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
        Slurm or package's runtime is written down under that name, or no backend has that
        id.
    """
    found = _package(str(spec.backend))
    if found is not None:
        if found.id == EnvBackendKind.LOCAL and found.origin == "builtin":
            # A directory here, as the run's own workspace is: one place, opened one way.
            return _here_env(Path(spec.workdir).expanduser(), found)
        return _backend_env(spec, role, found)
    opening = _LEGACY.get(str(spec.backend))
    if opening is None:
        raise EnvUnavailable(
            f"there is no env backend {spec.backend}: install one, or put one in "
            ".hmz/backends of the workspace"
        )
    return opening(spec, role)


def _package(backend: str) -> Backend | None:
    """The env backend package an id is answered by, or None for one none is.

    Raises nothing: a place that cannot be searched holds none.
    """
    from hmz.runtime.backending.finding import named

    try:
        return named(backend)
    except OSError:
        return None


def _backend_env(spec: EnvSpec, role: EnvRole | None, found: Backend) -> EnvDriver:
    """The driver for a machine an env backend package opens, on the runtime an `-e` names.

    Raises:
      EnvUnavailable: If no runtime of that backend is written down under that name.
    """
    from .environing_backend import BackendMachine, settings_of

    config = settings_of(found.id, spec.provider)
    if config is None:
        raise EnvUnavailable(
            f"no {found.id} runtime is saved as {spec.provider!r}: add one as "
            f"{_kept(found.id, spec.provider)}, or name none for the backend's defaults, "
            f"as {found.id}/<workdir>"
        )
    workdir = tidy_workdir(spec.workdir)
    machine = BackendMachine(
        found, spec.provider, config, workdir, role=role, named=spec.role
    )
    return MachineEnvDriver(machine, workdir)


def _ssh_env(spec: EnvSpec, role: EnvRole | None) -> EnvDriver:
    """The driver for a directory of an ssh host, saved as a runtime or named in brackets.

    Raises:
      EnvUnavailable: If the host is no ssh destination, or no ssh runtime is written down
        under that name.
    """
    del role
    from hmz.coganchor.machines import store

    from .environing_ssh import SSHMachine

    # A host in brackets is the destination `ssh` is handed as it is, which a runtime
    # saved under the same name never stands in for; a name is the runtime written down
    # under it, reached as it says.
    host = spec.provider.removeprefix("[").removesuffix("]")
    if host != spec.provider:
        return MachineEnvDriver(SSHMachine(host), tidy_workdir(spec.workdir))
    stored = store.find(machines.SSH, spec.provider)
    if not isinstance(stored, machines.SSHRuntime):
        if _unreadable(spec.provider):
            raise EnvUnavailable(
                f"the ssh host {spec.provider!r} cannot be read; fix or remove "
                f"it: {_kept(machines.SSH, spec.provider)}"
            )
        raise EnvUnavailable(
            f"no ssh host is saved as {spec.provider!r}: add it on the runtimes page "
            f"of /settings, or name a host not saved as ssh@[{spec.provider}]"
        )
    # One place, one name: what is derived from it is found by that name again.
    return MachineEnvDriver(
        SSHMachine(spec.provider, store.target(stored)), tidy_workdir(spec.workdir)
    )


def _docker_env(spec: EnvSpec, role: EnvRole | None) -> EnvDriver:
    """The driver for a container of its own on a docker runtime's daemon.

    Raises:
      EnvUnavailable: If no docker runtime is written down under that name -- none named
        being docker's default here -- or the workdir is not a path of its host.
    """
    from hmz.coganchor.machines import store

    from .environing_docker import LOCAL, DockerMachine

    stored = store.find(machines.DOCKER, spec.provider)
    if stored is not None and not isinstance(stored, machines.DockerRuntime):
        stored = None
    if stored is None and spec.provider:
        if _unreadable(spec.provider, machines.DOCKER):
            raise EnvUnavailable(
                f"the docker host {spec.provider!r} cannot be read; fix or "
                f"remove it: {_kept(machines.DOCKER, spec.provider)}"
            )
        raise EnvUnavailable(
            f"docker host {spec.provider!r} not found: add one, or name none for "
            "docker's default here, as docker/<workdir>"
        )
    workdir = tidy_workdir(spec.workdir)
    if not workdir.is_absolute():
        # Under the home of this machine's user, where the daemon's host is this machine;
        # anywhere else, nobody here knows whose home it would be.
        from hmz.coganchor.transport import Endpoint

        try:
            here = (store.daemon(stored) if stored is not None else Endpoint()).here
        except ValueError:
            here = False
        if not here:
            raise EnvUnavailable(
                f"{workdir} is on a remote docker host, so it must be an absolute path"
            )
        workdir = PurePosixPath(Path(str(workdir)).expanduser())
    machine = DockerMachine(
        spec.provider or LOCAL,
        workdir,
        stored=stored,
        role=role,
        named=spec.role,
        traced=True,
    )
    return MachineEnvDriver(machine, workdir)


def _swarm_env(spec: EnvSpec, role: EnvRole | None) -> EnvDriver:
    """The driver for a task of its own on a swarm runtime's swarm.

    Raises:
      EnvUnavailable: If no swarm runtime is written down under that name -- none named
        being the swarm this machine manages -- or the workdir is not absolute, or under the
        home of this machine's user where the manager is this machine.
    """
    from hmz.coganchor.machines import store

    from .environing_swarm import LOCAL, SwarmMachine

    stored = store.find(machines.SWARM, spec.provider)
    if stored is not None and not isinstance(stored, machines.SwarmRuntime):
        stored = None
    if stored is None and spec.provider:
        if _unreadable(spec.provider, machines.SWARM):
            raise EnvUnavailable(
                f"the docker swarm {spec.provider!r} cannot be read; fix or "
                f"remove it: {_kept(machines.SWARM, spec.provider)}"
            )
        raise EnvUnavailable(
            f"docker swarm {spec.provider!r} not found: add one, or name none for the "
            "swarm this machine manages, as swarm/<workdir>"
        )
    workdir = tidy_workdir(spec.workdir)
    if not workdir.is_absolute():
        # Under the home of this machine's user, where the manager is this machine -- whose
        # nodes are then taken to share it; anywhere else, nobody here knows whose it is.
        from hmz.coganchor.transport import Endpoint

        try:
            here = (store.daemon(stored) if stored is not None else Endpoint()).here
        except ValueError:
            here = False
        if not here:
            raise EnvUnavailable(
                f"{workdir} is on a remote docker swarm, so it must be an absolute path"
            )
        workdir = PurePosixPath(Path(str(workdir)).expanduser())
    machine = SwarmMachine(
        spec.provider or LOCAL,
        workdir,
        stored=stored,
        role=role,
        named=spec.role,
        traced=True,
    )
    return MachineEnvDriver(machine, workdir)


def _apple_container_env(spec: EnvSpec, role: EnvRole | None) -> EnvDriver:
    """The driver for an Apple container of its own on this Mac.

    Raises:
      EnvUnavailable: If no runtime of that backend is written down under that name -- none
        named being this Mac's containers with nothing saved.
    """
    from hmz.coganchor.machines import store

    from .environing_apple_container import LOCAL, AppleContainerMachine

    stored = store.find(machines.APPLE_CONTAINER, spec.provider)
    if stored is not None and not isinstance(stored, machines.AppleContainerRuntime):
        stored = None
    if stored is None and spec.provider:
        if _unreadable(spec.provider, machines.APPLE_CONTAINER):
            raise EnvUnavailable(
                f"the {spec.backend} host {spec.provider!r} cannot be read; fix or "
                f"remove it: {_kept(machines.APPLE_CONTAINER, spec.provider)}"
            )
        raise EnvUnavailable(
            f"{spec.backend} host {spec.provider!r} not found: add one, or name none "
            f"for this Mac's own, as {spec.backend}/<workdir>"
        )
    # Under the home of this machine's user, which is the one the containers run on.
    workdir = PurePosixPath(Path(str(tidy_workdir(spec.workdir))).expanduser())
    machine = AppleContainerMachine(
        spec.provider or LOCAL,
        workdir,
        stored=stored,
        role=role,
        named=spec.role,
        traced=True,
    )
    return MachineEnvDriver(machine, workdir)


def _slurm_env(spec: EnvSpec, role: EnvRole | None) -> EnvDriver:
    """The driver for a job of its own on the Slurm cluster this machine submits to.

    Raises:
      EnvUnavailable: If no Slurm runtime is written down under that name -- none named
        being the cluster's defaults.
    """
    from hmz.coganchor.machines import store

    from .environing_slurm import LOCAL, SlurmMachine

    stored = store.find(machines.SLURM, spec.provider)
    if stored is not None and not isinstance(stored, machines.SlurmRuntime):
        stored = None
    if stored is None and spec.provider:
        if _unreadable(spec.provider, machines.SLURM):
            raise EnvUnavailable(
                f"the Slurm cluster {spec.provider!r} cannot be read; fix or "
                f"remove it: {_kept(machines.SLURM, spec.provider)}"
            )
        raise EnvUnavailable(
            f"Slurm cluster {spec.provider!r} not found: add one, or name none for the "
            "cluster's defaults, as slurm/<workdir>"
        )
    # Under the home of this machine's user, who is whom the job runs as on its node.
    workdir = PurePosixPath(Path(str(tidy_workdir(spec.workdir))).expanduser())
    machine = SlurmMachine(
        spec.provider or LOCAL, workdir, stored=stored, role=role, named=spec.role
    )
    return MachineEnvDriver(machine, workdir)


#: The backends Humanize opens itself, by id, until each is an env backend package of its
#: own: an id an env backend package answers is opened by that package instead.
_LEGACY: dict[str, Callable[[EnvSpec, EnvRole | None], EnvDriver]] = {
    EnvBackendKind.SSH.value: _ssh_env,
    EnvBackendKind.DOCKER.value: _docker_env,
    EnvBackendKind.SWARM.value: _swarm_env,
    EnvBackendKind.APPLE_CONTAINER.value: _apple_container_env,
    EnvBackendKind.SLURM.value: _slurm_env,
}


def _kept(backend: str, name: str) -> str:
    """Where the runtime of that name is written down, as somebody correcting it finds it."""
    from hmz.coganchor import settings

    return f"runtimes.{backend}.{name} in {settings.where()}"


def _unreadable(name: str, backend: str = "ssh") -> bool:
    """Whether something is written down as the runtime of that name, and cannot be read.

    Which is not a name to hand `ssh` instead: whatever it would reach is not what was written
    down, and a run on it would be a run somewhere nobody meant.
    """
    from hmz.coganchor.machines import store

    try:
        return store.saved(backend, name)
    except ValueError:
        return False  # a name no runtime may have, which is a host


def local_env(workdir: Path) -> EnvDriver:
    """Makes the driver for a directory on this machine: what fills a `LocalEnv` role.

    A machine of Humanize's own `local` env backend -- never one a nearer place has under
    that id -- opened as every backend's is, through its host, once per process started, and
    opened now, before it is handed back: what it has and whether its directory is there are
    known at once, as of this machine they always are, and everything done there is then
    done directly, through no host. Opening blocks; a caller on a loop calls it off the loop.

    Args:
      workdir: The directory, which is the workspace a run was started in; a relative one
        is taken from where this process is.

    Returns:
      A driver serving every environment capability.

    Raises:
      EnvUnavailable: If there is no directory there, or no `local` env backend.
    """
    return _here_env(workdir, _builtin_local())


def _builtin_local() -> Backend | None:
    """Humanize's own `local` backend, whatever a nearer place has under its id.

    Never one a project, the user or a flowverse put there: a run's workspace is opened
    whether or not anything names it, and what opens it is Humanize's, as before there were
    backends. Another `local` is what an `-e` naming it opens.
    """
    from hmz.runtime.backending.finding import backends

    try:
        found = backends()
    except OSError:
        return None
    return next(
        (
            one
            for one in (*found.backends, *found.shadowed)
            if one.id == EnvBackendKind.LOCAL and one.origin == "builtin"
        ),
        None,
    )


def _here_env(workdir: Path, found: Backend | None) -> EnvDriver:
    """The driver for a directory on this machine, opened by Humanize's `local` backend.

    Raises:
      EnvUnavailable: If there is no directory there, or no such backend.
    """
    from .environing_backend import BackendMachine, settings_of

    # Lexically, as `os.path.abspath` does: a workspace reached through a link keeps the
    # name it was given, and is one place however many `..` it was written with.
    at = PurePosixPath(posixpath.normpath(workdir.expanduser().absolute()))
    if not Path(at).is_dir():
        raise EnvUnavailable(f"there is no directory {at} on this machine")
    if found is None:
        raise EnvUnavailable(
            "there is no env backend local: Humanize's own is missing from its install"
        )
    machine = BackendMachine(found, "", settings_of(found.id, "") or {}, at)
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
    from .specs import fallbacks

    onward = fallbacks(spec)
    if role is not None and role.backend is not None:
        # A role typed as one backend's own is never moved onto another.
        onward = [one for one in onward if one.backend == role.backend]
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
    return f"{spec.backend}:{spec.provider}"
