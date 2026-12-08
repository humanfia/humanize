"""The runtimes -- the machines a flow's environments may be put on -- and what each has.

A runtime is an ssh host, a docker daemon, a docker swarm, this Mac's Apple containers or the
Slurm cluster this machine submits to, written down under a name, which an `-e` then names
instead of spelling out how it is reached.
The store is :mod:`hmz.coganchor.machines.store` and reading an ssh config is
:mod:`hmz.coganchor.machines.sshconfig`; both are reached from here, and so is asking one of
them what it has -- which is the cluster's `sinfo`, or the `check` of the env backend package
a runtime is of (an ssh host's, a docker daemon's, a docker swarm's and Apple's containers'
among them) -- so that a runtime written down one way is one every way in offers a moment
later, and checked the same way wherever it is checked from.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.model import machines

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable

    from hmz.envbackends import Check
    from hmz.model.machines import (
        Runtime,
        SlurmRuntime,
        SSHHost,
        SSHRuntime,
    )
    from hmz.runtime.backending.hosting import Host

__all__ = ["Checked", "Runtimes"]

#: How long a runtime is given to answer when it is checked.
CHECKING = 30.0


@dataclass(frozen=True, slots=True)
class Checked:
    """What a runtime said when it was asked what it has.

    Attributes:
      reached: Whether it answered at all.
      said: Why it did not, in its own words, or "" where it did.
      home: Where the login's home is, for an ssh host.
      cpus: How many CPUs it has.
      memory: How many bytes of memory.
      gpus: Its GPUs, by device id: every one it lists, answering or not.
      usable: Those of `gpus` that answer, for a docker daemon whose host could be asked
        which do; None where nobody could ask.
      gpu_memory: The bytes the smallest of those GPUs has, or 0 where nothing said.
      runtimes: The OCI runtimes a docker daemon offers, its default first.
      version: The docker daemon's version, Apple's container system's, or Slurm's.
      short: What the runtime was written down as handing out and it has not got.
      nodes: A swarm's nodes that may be given a task -- ready, and not drained or paused --
        or a Slurm partition's that may be given a job -- up, and neither drained nor down
        --, each by its host name; `cpus` and `memory` are what those have all told.
    """

    reached: bool
    said: str = ""
    home: str = ""
    cpus: float = 0.0
    memory: int = 0
    gpus: tuple[str, ...] = ()
    usable: tuple[str, ...] | None = None
    gpu_memory: int = 0
    runtimes: tuple[str, ...] = ()
    version: str = ""
    short: tuple[str, ...] = ()
    nodes: tuple[str, ...] = ()


class Runtimes:
    """Every runtime there is, how to make one, and asking one what it has.

    A runtime is an ssh host, a docker daemon, a docker swarm, this Mac's Apple containers or
    the Slurm cluster this machine submits to, saved under a name: used as an environment when
    an `-e` names it, and moved off down its `fallback` -- other runtimes, each
    `<backend>:<name>` -- where it cannot hold one.
    """

    def kinds(self) -> list[str]:
        """Every backend an environment can be put on, as `-e` spells each, `local` first."""
        from hmz.flows import EnvBackendKind

        return [kind.value for kind in EnvBackendKind]

    def all(self, backend: str = "") -> list[Runtime]:
        """Every runtime, or one backend's: by backend, then by name."""
        from hmz.coganchor.machines import store

        return store.runtimes(backend)

    def find(self, backend: str, name: str) -> Runtime | None:
        """The runtime of that backend under that name, or None."""
        from hmz.coganchor.machines import store

        return store.find(backend, name)

    def saved(self, backend: str, name: str) -> bool:
        """Whether one is written down under that name, whether or not it reads.

        Raises:
          ValueError: If the backend is not `ssh`, `docker`, `swarm`, `apple-container` or
            `slurm`, or the name is not one a runtime may have -- which is what asks it of a
            name before it is made.
        """
        from hmz.coganchor.machines import store

        return store.saved(backend, name)

    def new(self, backend: str, name: str, **fields: Any) -> Runtime:
        """One runtime, checked, and written nowhere.

        Args:
          backend: `ssh`, `docker`, `swarm`, `apple-container` or `slurm`.
          name: What it is to be called.
          **fields: The rest of it, by field, as `held()` writes them.

        Returns:
          It, for :meth:`add` or :meth:`write`.

        Raises:
          ValueError: For a field that backend has not got, or a value it cannot take.
        """
        return machines.new(backend, name, **fields)

    def add(self, runtime: Runtime) -> Runtime:
        """Writes a new runtime down.

        Raises:
          ValueError: If there is one of that backend under that name already.
          OSError: If it cannot be written.
        """
        from hmz.coganchor.machines import store

        return store.add(runtime)

    def write(self, runtime: Runtime) -> Runtime:
        """Writes a runtime down, whole, over whatever was under its name.

        Raises:
          OSError: If it cannot be written.
        """
        from hmz.coganchor.machines import store

        return store.write(runtime)

    def remove(self, backend: str, name: str) -> bool:
        """Takes one away, and says whether there was one.

        Raises:
          ValueError: If the backend or the name is not one there could be.
        """
        from hmz.coganchor.machines import store

        return store.remove(backend, name)

    def discovered(
        self, backend: str, source: str | os.PathLike[str] | None = None
    ) -> list[dict[str, Any]]:
        """The runtimes an env backend finds set up on this machine, each its settings.

        Args:
          backend: The backend's id.
          source: Where it is to look, as it reads it -- for ssh, an ssh config file --, or
            None for where it looks by default.

        Returns:
          Each runtime's settings, its name under `name`; none for a backend that finds none.

        Raises:
          OSError: If the backend cannot be found or started, or failed looking.
        """
        from hmz.flows import EnvError

        where = os.fspath(source) if source is not None else ""

        async def finding(host: Host) -> list[dict[str, Any]]:
            if "discover" not in await host.can():
                return []
            return await host.discover(where)

        try:
            return _hosted(backend, finding)
        except EnvError as why:
            raise OSError(str(why)) from why

    def hosts(self, config: str | os.PathLike[str] | None = None) -> list[SSHHost]:
        """Every host an ssh config names, each as `ssh -G` resolves it: what may be imported.

        Which hosts there are is what the ssh backend discovers; what each comes to is asked
        of `ssh -G`, under that config.

        Args:
          config: The config file, or None for the user's own.

        Raises:
          OSError: If there is no `ssh`, or it cannot read the config.
        """
        from hmz.coganchor.machines import sshconfig

        found = self.discovered(machines.SSH, config)
        flags = ("-F", os.path.expanduser(config)) if config is not None else ()  # noqa: PTH111
        return [
            sshconfig.resolve(alias, flags, alias=alias)
            for alias in (str(one.get("alias") or "") for one in found)
            if alias
        ]

    def import_ssh(
        self,
        config: str | os.PathLike[str] | None = None,
        names: Iterable[str] | None = None,
        *,
        update: bool = False,
    ) -> list[SSHRuntime]:
        """Writes an ssh runtime down for each host an ssh config names.

        The hosts are what the ssh backend discovers in the config, each as it says to save
        it; which of them are written, and over what, is the store's to say.

        Args:
          config: The config file, or None for the user's own.
          names: The hosts to import, by their `Host`, or None for all of them.
          update: Whether to write over one of that name already there.

        Returns:
          What was written, in the order the config names them.

        Raises:
          ValueError: If `names` names a host the config does not, or the config is under a
            home there is none of.
          OSError: If one cannot be written, or the config cannot be read.
        """
        from hmz.coganchor.machines import store

        if config is not None:
            machines.expanded(os.fspath(config), "the config")
        found = self.discovered(machines.SSH, config)
        return store.imports(found, names, update=update)

    def resolve(self, runtime: SSHRuntime) -> SSHHost:
        """What `ssh` makes of an ssh runtime -- machine, login, port, keys -- reaching nothing.

        Raises:
          OSError: If there is no `ssh`, or it cannot read the config it is told to.
        """
        from hmz.coganchor.machines import sshconfig
        from hmz.coganchor.transport import ssh_flags

        port = ("-p", str(runtime.port)) if runtime.port else ()
        return sshconfig.resolve(
            runtime.login(),
            (*ssh_flags(runtime.settings()), *port),
            alias=runtime.name,
        )

    def check(self, runtime: Runtime, seconds: float = CHECKING) -> Checked:
        """Asks a runtime what it has, waiting at most so long for it to answer.

        A Slurm cluster is asked `sinfo`, which nodes of its partition may take a job. A
        runtime of a backend that is a package -- an ssh host's, a docker daemon's, a docker
        swarm's and Apple's containers' among them -- is checked by that
        backend's own `check`, in this process's host of it: an ssh host is asked what a run
        asks one when it is first reached -- its home, CPUs, memory and GPUs -- with nobody
        to type a password.

        Args:
          runtime: The runtime.
          seconds: How long it is given.

        Returns:
          What it said, or why it said nothing -- never raising, even for a runtime that
          can no longer be reached the way it was written down.
        """
        from hmz.model.machines import SlurmRuntime, SSHRuntime

        try:
            if isinstance(runtime, SSHRuntime):
                # The ssh backend says where home is as `home: <path>`, which the settings
                # page shows beside what the host has.
                checked, message = _checked(runtime, seconds)
                if checked.reached and message.startswith("home: "):
                    return dataclasses.replace(
                        checked, home=message.removeprefix("home: ")
                    )
                return checked
            if isinstance(runtime, SlurmRuntime):
                return _slurm(runtime, seconds)
            return _packaged(runtime, seconds)
        except (ValueError, OSError, RuntimeError) as error:
            return Checked(reached=False, said=str(error))


def _asked(argv: list[str], seconds: float) -> tuple[int, str, str]:
    """Runs one short command with nobody to answer it, for its status and both streams.

    In a session of its own, so that an `ssh` wanting a password or a host key confirmed has
    no terminal to ask on, and told never to ask a program instead, so that it fails rather
    than waits on nobody.
    """
    try:
        said = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=seconds,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, "SSH_ASKPASS_REQUIRE": "never"},
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"it did not answer within {seconds:g}s"
    except OSError as error:
        return 127, "", str(error)
    return said.returncode, said.stdout, said.stderr


def _last(said: str, status: int) -> str:
    """The last thing a command said, or its status where it said nothing."""
    lines = [line for line in said.strip().splitlines() if line.strip()]
    return lines[-1].strip() if lines else f"exit status {status}"


def _hosted[T](backend: str, asking: Callable[[Host], Awaitable[T]]) -> T:
    """Asks the host of the env backend of an id something, from a thread that may wait.

    On a loop of its own, on a thread of its own, so that it is the same from a thread a loop
    runs on as from any other.

    Raises:
      EnvUnavailable: If no backend of that id is found, or its host cannot be started.
      EnvError: What the backend raised.
    """
    from concurrent.futures import ThreadPoolExecutor

    from hmz.flows import EnvUnavailable
    from hmz.runtime.backending.finding import named
    from hmz.runtime.backending.hosting import hosted

    try:
        found = named(backend)
    except OSError as why:
        raise EnvUnavailable(
            f"the env backend {backend} cannot be found: {why}"
        ) from why
    if found is None:
        raise EnvUnavailable(f"there is no env backend {backend}")
    host = hosted(found)

    async def asked() -> T:
        return await asking(host)

    with ThreadPoolExecutor(1, thread_name_prefix=f"hmz-{backend}") as pool:
        return pool.submit(asyncio.run, asked()).result()


def _settings(runtime: Runtime) -> dict[str, Any]:
    """A runtime's settings as its backend's `Config` reads them: what Humanize keeps aside.

    Its name, and none of what is Humanize's own -- the runtimes it falls back to and the
    workdir it was saved with -- as a run hands them to the backend.
    """
    return {
        **{
            key: value
            for key, value in runtime.held().items()
            if key not in ("backend", "name", "fallback", "workdir")
        },
        "name": runtime.name,
    }


def _checked(runtime: Runtime, seconds: float) -> tuple[Checked, str]:
    """A runtime of a backend that is a package, reached or not as its own `check` says.

    Where :func:`_packaged` reads a check as what the runtime hands out, this reads it as
    whether the machine answered: `ok` is reached, and what it found is what it has.

    Returns:
      What it said, and the line the backend said it in.
    """
    from hmz.flows import EnvError

    async def checking(host: Host) -> Check:
        return await asyncio.wait_for(host.check(_settings(runtime)), seconds + 5)

    try:
        said = _hosted(runtime.backend, checking)
    except TimeoutError:
        why = f"it did not answer within {seconds:g}s"
        return Checked(reached=False, said=why), why
    except EnvError as error:
        return Checked(reached=False, said=str(error)), str(error)
    if not said.ok:
        return Checked(reached=False, said=said.message), said.message
    held = said.resources
    if held is None:
        return Checked(reached=True), said.message
    return Checked(
        reached=True,
        cpus=float(held.cpu_count),
        memory=held.memory,
        gpus=tuple(str(one) for one in range(held.gpu_count)),
        gpu_memory=held.gpu_memory,
    ), said.message


def _packaged(runtime: Runtime, seconds: float) -> Checked:
    """A runtime of a backend that is a package, asked through its host what `check` says.

    Its settings are what it is written down as, less what is Humanize's own -- where it
    falls back to and the workdir it was saved with -- its name under `name`, as an
    environment opened on it hands them. Given up on after `seconds`.

    Raises:
      OSError: If no package answers its backend.
      RuntimeError: If its host could not be asked.
    """
    import asyncio
    import concurrent.futures

    from hmz.runtime.backending.finding import named
    from hmz.runtime.backending.hosting import hosted

    found = named(runtime.backend)
    if found is None:
        raise OSError(f"there is no env backend {runtime.backend}")
    config = {
        key: value
        for key, value in runtime.held().items()
        if key not in ("backend", "fallback", "workdir")
    }
    host = hosted(found)
    try:
        # A loop of its own, in a thread of its own where this one already runs one.
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            said = pool.submit(
                # Its own time, and its host's to answer besides.
                asyncio.run,
                asyncio.wait_for(host.check(config), seconds + 5),
            ).result()
    except TimeoutError:
        return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
    except Exception as error:
        raise RuntimeError(str(error)) from error
    has = said.resources
    if has is None:
        return Checked(reached=False, said=said.message or "it is not usable")
    details = said.details

    def listed(key: str) -> tuple[str, ...]:
        value = details.get(key)
        return (
            tuple(str(one) for one in cast("list[Any]", value))
            if isinstance(value, list)
            else ()
        )

    # What else the backend found, by name, where it said it -- a docker daemon's version,
    # its GPUs and those that answer, its OCI runtimes, what it is short of; a backend that
    # says nothing else says its version as its message, and what it is short of as its
    # message where it answered but is not usable.
    return Checked(
        reached=True,
        home=str(details.get("home") or ""),
        cpus=float(has.cpu_count),
        memory=has.memory,
        gpus=listed("gpus"),
        usable=listed("usable") if isinstance(details.get("usable"), list) else None,
        gpu_memory=has.gpu_memory,
        runtimes=listed("runtimes"),
        version=str(details.get("version") or (said.message if said.ok else "")),
        short=listed("short") or (() if said.ok else (said.message,)),
        nodes=listed("nodes"),
    )


#: The states of a Slurm node that may be given a job, as `sinfo` names them, less the `~`,
#: `#`, `!`, `%`, `$`, `@` and `^` it adds for a node powered down, powering up or down,
#: rebooting or reserved -- but not the `*` of one that is not responding, which may not.
_TAKING = frozenset(
    {"idle", "mix", "mixed", "alloc", "allocated", "comp", "completing"}
)


def _slurm(saved: SlurmRuntime, seconds: float) -> Checked:
    """A Slurm cluster, asked `sinfo` which nodes of its partition may take a job.

    `sinfo --version` says whether there is a Slurm here to ask at all; the nodes of the
    runtime's partition -- the cluster's default where it names none -- and what each has
    are then held up against what it was written down as handing out.
    """
    began = time.monotonic()
    status, out, err = _asked(["sinfo", "--version"], seconds)
    if status:
        return Checked(reached=False, said=_last(err, status))
    version = out.strip().removeprefix("slurm").strip()
    left = seconds - (time.monotonic() - began)
    if left <= 0:
        return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
    partition = ["--partition", saved.partition] if saved.partition else []
    status, out, err = _asked(
        ["sinfo", "--noheader", "--Node", *partition, "--format", "%N|%c|%m|%t"], left
    )
    if status:
        return Checked(reached=False, said=_last(err, status))
    seen: dict[str, tuple[float, int]] = {}
    for line in out.splitlines():
        name, cpus, memory, state = [*line.strip().split("|"), "", "", "", ""][:4]
        if (
            not name
            or state.endswith("*")
            or state.rstrip("~#!%$@^").lower() not in _TAKING
        ):
            continue
        try:
            seen[name] = (float(cpus), int(memory.rstrip("+")) << 20)
        except ValueError:
            continue
    cpus = sum(one[0] for one in seen.values())
    memory = sum(one[1] for one in seen.values())
    short: list[str] = []
    if not seen:
        short.append(
            f"no node of partition {saved.partition} may take a job"
            if saved.partition
            else "no node of the cluster may take a job"
        )
    if saved.cpus > cpus:
        short.append(f"it is to hand out {saved.cpus:g} CPUs and has {cpus:g}")
    if saved.memory > memory:
        short.append(f"it is to hand out {saved.memory} bytes and has {memory}")
    return Checked(
        reached=True,
        cpus=cpus,
        memory=memory,
        version=version,
        short=tuple(short),
        nodes=tuple(sorted(seen)),
    )
