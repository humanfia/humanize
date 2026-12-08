"""The runtimes -- the machines a flow's environments may be put on -- and what each has.

A runtime is a machine of an env backend -- an ssh host, a docker daemon, a docker swarm, this
Mac's Apple containers, the Slurm cluster this machine submits to, or one of any backend found
as a package -- written down under a name, which an `-e` then names instead of spelling out how
it is reached. Every one is the same record (:class:`~hmz.model.machines.Runtime`), whatever
its backend: what its config may be is that backend's `Config`'s to say, asked of the host the
backend runs in (:mod:`hmz.runtime.backending.hosting`) -- its schema, whether settings are
what it takes, what it finds set up on this machine, and what a runtime has when it is
checked. The store is :mod:`hmz.coganchor.machines.store`; both are reached from here, so that
a runtime written down one way is one every way in offers a moment later, and checked the
same way wherever it is checked from.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.model import machines

if TYPE_CHECKING:
    from collections.abc import (
        Awaitable,
        Callable,
        Coroutine,
        Iterable,
        Mapping,
        Sequence,
    )

    from hmz.envbackends import Check
    from hmz.model.machines import Runtime, SSHHost
    from hmz.runtime.backending.finding import Backend
    from hmz.runtime.backending.hosting import Host

__all__ = ["Checked", "Described", "Discovered", "Runtimes", "checked"]

#: How long a runtime is given to answer when it is checked.
CHECKING = 30.0

#: How long a backend's host is given to say what it is, as every backend is described.
DESCRIBING = 30.0


@dataclass(frozen=True, slots=True)
class Checked:
    """What a runtime said when it was asked what it has.

    Read off its backend's `Check` the same way for every backend: reached where it is usable
    or could at least say what it has, and every other figure from what it found.

    Attributes:
      reached: Whether it answered at all: its check was `ok`, or said what it has.
      said: The line its check said -- why it is not usable, or what it found -- or why it
        could not be asked.
      home: Where the login's home is, where the backend says (`details.home`).
      cpus: How many CPUs it has.
      memory: How many bytes of memory.
      gpus: Its GPUs, by device id: every one it lists, answering or not -- or, where it lists
        none by id, as many as it counts, by their place.
      usable: Those of `gpus` that answer, where the backend could ask which do; else None.
      gpu_memory: The bytes the smallest of those GPUs has, or 0 where nothing said.
      runtimes: What a machine may be run under -- a docker daemon's OCI runtimes -- the
        default first.
      version: The version of what answered, as the backend says it.
      short: What the runtime was written down as handing out and it has not got: as the
        backend lists it, or its line where it answered and is not usable.
      nodes: The hosts that may take a machine -- a swarm's nodes, a Slurm partition's --
        where `cpus` and `memory` are what those have all told.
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


@dataclass(frozen=True, slots=True)
class Described:
    """One env backend a runtime may be written down for, and the form one of it is made on.

    Attributes:
      id: What `-e` names it by, and `runtimes.<id>` keeps its runtimes under.
      name: What it is shown as.
      description: One line about it.
      source: Where it was found: `builtin`, `local`, `user` or `flowverse`.
      env_mixins: The machine mixins an environment on it may be declared with.
      pool: The pool roles it fills: `accelerated`, `compute` or `none`.
      here_default: Whether `-e <id>/<path>`, naming no runtime, is it on this machine.
      schema: The JSON Schema of its `Config`, each field's form hints in it (`label`,
        `order`, `secret`, `file`, `textarea`, `readOnly`); None where its host could not say.
      discovers: Whether it finds runtimes set up on this machine (`runtimes.discover`).
      addresses: Whether it reaches a machine nobody saved, `-e <id>@[<address>]/...`.
      error: Why its host could not be asked, or "" where it answered.
    """

    id: str
    name: str
    description: str
    source: str
    env_mixins: tuple[str, ...]
    pool: str
    here_default: bool
    schema: dict[str, Any] | None
    discovers: bool
    addresses: bool
    error: str = ""


@dataclass(frozen=True, slots=True)
class Discovered:
    """One runtime an env backend found set up on this machine, as it says to save it.

    Attributes:
      name: What it would be saved as.
      config: The rest of its settings, as `runtimes.set` takes a config.
      saved: Whether a runtime of that backend is saved under that name already.
    """

    name: str
    config: dict[str, Any]
    saved: bool


class Runtimes:
    """Every runtime there is, how to make one, and asking one what it has.

    A runtime is a machine of an env backend saved under a name: used as an environment when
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
          ValueError: If the backend is no env backend's id, or the name is not one a
            runtime may have -- which is what asks it of a name before it is made.
        """
        from hmz.coganchor.machines import store

        return store.saved(backend, name)

    def new(
        self,
        backend: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
    ) -> Runtime:
        """One runtime, checked by its backend's `Config`, and written nowhere.

        Args:
          backend: The backend's id.
          name: What it is to be called.
          config: Its settings as its backend's `Config` reads them, but its name: what is
            left out is as the `Config` defaults it.
          workdir: Where an `-e` naming it with no workdir works, or "".
          fallback: The runtimes it falls back to, each `<backend>:<name>`.

        Returns:
          It, its config as it was given, for :meth:`add` or :meth:`write`.

        Raises:
          ValueError: For a name, a workdir or a fallback no runtime may have; a backend
            there is none of, or whose host cannot be started; or a config its `Config` does
            not take, saying why in its words.
        """
        from hmz.flows import EnvError

        given = dict(config or {})
        if taken := sorted({"backend", "name", *machines.HUMANIZE} & set(given)):
            raise ValueError(f"say {', '.join(taken)} beside the config, not in it")
        # What is Humanize's own first, which no backend is asked about.
        machines.new(backend, name, workdir=workdir, fallback=list(fallback))

        async def validating(host: Host) -> dict[str, Any]:
            return await host.validate({**given, "name": name})

        try:
            _hosted(backend, validating)
        except EnvError as why:
            raise ValueError(str(why)) from why
        # Kept as it was given, which the `Config` read: not as the `Config` dumps it, which
        # may spell a field otherwise than it reads one, or mask a secret.
        return machines.new(
            backend, name, **given, workdir=workdir, fallback=list(fallback)
        )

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

    def backends(self) -> list[Described]:
        """Every env backend a runtime may be written down for, and what one of it is made of.

        Every backend found but `local` -- the machine hmz runs on, which has no runtimes --
        by id: what its `hmz.toml` says, and what its host says of its `Config`. Each host is
        asked at once, and a backend whose host cannot be started is described all the same,
        saying why.
        """
        from hmz.runtime.backending.finding import backends

        found = [one for one in backends().backends if one.id != "local"]

        async def describing() -> list[Described]:
            return list(await asyncio.gather(*(_described(one) for one in found)))

        return sorted(_on_a_thread(describing), key=lambda one: one.id)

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

    def discover(
        self, backend: str, source: str | os.PathLike[str] | None = None
    ) -> list[Discovered]:
        """The runtimes an env backend finds set up on this machine, and which are saved.

        Each as the backend says to save it, by name, in the order it found them: what
        `runtimes.set` would be given to save it as a runtime of its own.

        Args:
          backend: The backend's id.
          source: Where it is to look, as it reads it, or None for where it looks by default.

        Raises:
          OSError: If the backend cannot be found or started, or failed looking.
        """
        from hmz.coganchor.machines import store

        found: list[Discovered] = []
        for one in self.discovered(backend, source):
            name = str(one.get("name") or "")
            config = {
                key: value
                for key, value in one.items()
                if key not in ("name", "backend", *machines.HUMANIZE)
            }
            found.append(
                Discovered(
                    name,
                    config,
                    bool(name) and store.find(backend, name) is not None,
                )
            )
        return found

    def imports(
        self,
        backend: str,
        source: str | os.PathLike[str] | None = None,
        names: Iterable[str] | None = None,
        *,
        update: bool = False,
    ) -> list[Runtime]:
        """Writes a runtime down for each one an env backend finds set up on this machine.

        Which are written, and over what, is the store's to say
        (:func:`hmz.coganchor.machines.store.imports`).

        Args:
          backend: The backend's id.
          source: Where it is to look, or None for where it looks by default.
          names: The ones to import, each by its name or -- for an ssh host -- its `Host`,
            or None for every one.
          update: Whether to write over one an import made already.

        Returns:
          What was written, in the order they were found.

        Raises:
          ValueError: If `names` names one that was not found, or the source is under a home
            there is none of.
          OSError: If one cannot be written, or the backend failed looking.
        """
        from hmz.coganchor.machines import store

        if source is not None:
            machines.expanded(os.fspath(source), "the source")
        found = self.discovered(backend, source)
        return store.imports(backend, found, names, update=update)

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

    def check(self, runtime: Runtime, seconds: float = CHECKING) -> Checked:
        """Asks a runtime what it has, waiting at most so long for it to answer.

        Its backend's own `check`, in this process's host of it, given what the runtime is
        written down as -- its config, its name under `name` -- and read the same way
        whatever the backend (:func:`checked`).

        Args:
          runtime: The runtime.
          seconds: How long it is given.

        Returns:
          What it said, or why it said nothing -- never raising, even for a runtime that
          can no longer be reached the way it was written down.
        """
        from hmz.flows import EnvError

        async def checking(host: Host) -> Check:
            return await asyncio.wait_for(host.check(runtime.settings()), seconds + 5)

        try:
            return checked(_hosted(runtime.backend, checking))
        except TimeoutError:
            return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
        except (EnvError, ValueError, OSError, RuntimeError) as error:
            return Checked(reached=False, said=str(error))


def checked(said: Check) -> Checked:
    """What a backend's `Check` says a runtime has, read the same way for every backend.

    Reached where it is `ok`, or where it said what it has though it is not usable -- short
    of something it is to hand out. Every other figure is what it found: its resources, and
    each of its `details` by name.
    """
    details = said.details
    has = said.resources

    def listed(key: str) -> tuple[str, ...]:
        value = details.get(key)
        return (
            tuple(str(one) for one in cast("list[Any]", value))
            if isinstance(value, list)
            else ()
        )

    reached = said.ok or has is not None
    gpus = listed("gpus")
    if not gpus and has is not None:
        gpus = tuple(str(one) for one in range(has.gpu_count))
    short = listed("short")
    if not short and reached and not said.ok:
        short = (said.message or "it is not usable",)
    return Checked(
        reached=reached,
        said=said.message or ("" if reached else "it is not usable"),
        home=str(details.get("home") or ""),
        cpus=float(has.cpu_count) if has is not None else 0.0,
        memory=has.memory if has is not None else 0,
        gpus=gpus,
        usable=listed("usable") if isinstance(details.get("usable"), list) else None,
        gpu_memory=has.gpu_memory if has is not None else 0,
        runtimes=listed("runtimes"),
        version=str(details.get("version") or ""),
        short=short,
        nodes=listed("nodes"),
    )


async def _described(found: Backend) -> Described:
    """One backend found, as :meth:`Runtimes.backends` describes it."""
    from hmz.runtime.backending.hosting import hosted

    said = found.manifest
    schema: dict[str, Any] | None = None
    can: frozenset[str] = frozenset()
    error = ""
    try:
        host = hosted(found)
        can = await asyncio.wait_for(host.can(), DESCRIBING)
        schema = await asyncio.wait_for(host.schema(), DESCRIBING)
    except TimeoutError:
        error = f"its host did not answer within {DESCRIBING:g}s"
    except Exception as why:  # noqa: BLE001 -- one backend's failure is said beside it
        error = str(why) or type(why).__name__
    return Described(
        id=found.id,
        name=said.name,
        description=said.description,
        source=found.origin,
        env_mixins=tuple(said.backend.env_mixins),
        pool=said.backend.pool,
        here_default=said.backend.here_default,
        schema=schema,
        discovers="discover" in can,
        addresses=said.backend.address is not None or "address" in can,
        error=error,
    )


def _on_a_thread[T](asking: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Awaits something on a loop of its own, on a thread of its own.

    So that it is the same from a thread a loop runs on as from any other.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(1, thread_name_prefix="hmz-runtimes") as pool:
        return pool.submit(asyncio.run, asking()).result()


def _hosted[T](backend: str, asking: Callable[[Host], Awaitable[T]]) -> T:
    """Asks the host of the env backend of an id something, from a thread that may wait.

    Raises:
      EnvUnavailable: If no backend of that id is found, or its host cannot be started.
      EnvError: What the backend raised.
    """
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

    return _on_a_thread(asked)
