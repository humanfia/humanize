"""The runtimes -- the machines a flow's environments may be put on -- and what each has.

A runtime is a machine of an env driver -- an ssh host, a docker daemon, a docker swarm, this
Mac's Apple containers, the Slurm cluster this machine submits to, or one of any driver found
as a package -- written down under a name, which an `-e` then names instead of spelling out how
it is reached. Every one is the same record (:class:`~hmz.model.machines.Runtime`), whatever
its driver: what its config may be is that driver's `Config`'s to say, asked of the driver
imported into this process (:mod:`hmz.runtime.envdriving.hosting`) -- its schema, whether
settings are what it takes, what it finds set up on this machine, and what a runtime has when it is
checked. The store is :mod:`hmz.coganchor.machines.store`; both are reached from here, so that
a runtime written down one way is one every way in offers a moment later, and checked the
same way wherever it is checked from.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.daemon._internal.model import machines

if TYPE_CHECKING:
    from collections.abc import (
        Awaitable,
        Callable,
        Coroutine,
        Iterable,
        Mapping,
        Sequence,
    )

    from hmz.daemon._internal.model.machines import Runtime
    from hmz.envdrivers import Check
    from hmz.runtime.envdriving.finding import Driver
    from hmz.runtime.envdriving.hosting import Host

__all__ = ["Checked", "Described", "Discovered", "Runtimes", "checked"]

#: How long a runtime is given to answer when it is checked.
CHECKING = 30.0

#: How long a driver is given to say what it is, as every driver is described.
DESCRIBING = 30.0


@dataclass(frozen=True, slots=True)
class Checked:
    """What a runtime said when it was asked what it has.

    Read off its driver's `Check` the same way for every driver: reached where it is usable
    or could at least say what it has, and every other figure from what it found.

    Attributes:
      reached: Whether it answered at all: its check was `ok`, or said what it has.
      said: The line its check said -- why it is not usable, or what it found -- or why it
        could not be asked.
      home: Where the login's home is, where the driver says (`details.home`).
      cpus: How many CPUs it has.
      memory: How many bytes of memory.
      gpus: Its GPUs, by device id: every one it lists, answering or not -- or, where it lists
        none by id, as many as it counts, by their place.
      usable: Those of `gpus` that answer, where the driver could ask which do; else None.
      gpu_memory: The bytes the smallest of those GPUs has, or 0 where nothing said.
      runtimes: What a machine may be run under -- a docker daemon's OCI runtimes -- the
        default first.
      version: The version of what answered, as the driver says it.
      short: What the runtime was written down as handing out and it has not got: as the
        driver lists it, or its line where it answered and is not usable.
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
    """One env driver a runtime may be written down for, and the form one of it is made on.

    Attributes:
      id: What `-e` names it by, and `runtimes.<id>` keeps its runtimes under.
      name: What it is shown as.
      description: One line about it.
      source: Where it was found: `builtin`, `user` or `flowverse`.
      env_mixins: The machine mixins an environment on it may be declared with.
      pool: The pool roles it fills: `accelerated`, `compute` or `none`.
      here_default: Whether `-e <id>/<path>`, naming no runtime, is it on this machine.
      schema: The JSON Schema of its `Config`, each field's form hints in it (`label`,
        `order`, `secret`, `file`, `textarea`, `advanced`, `readOnly`); None where its driver
        could not say.
      discovers: Whether it finds runtimes set up on this machine (`runtimes.discover`).
      addresses: Whether it reaches a machine nobody saved, `-e <id>@[<address>]/...`.
      error: Why its driver could not be asked, or "" where it answered.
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
    """One runtime an env driver found set up on this machine, as it says to save it.

    Attributes:
      name: What it would be saved as.
      config: The rest of its settings, as `runtimes.set` takes a config.
      saved: Whether a runtime of that driver is saved under that name already.
    """

    name: str
    config: dict[str, Any]
    saved: bool


class Runtimes:
    """Every runtime there is, how to make one, and asking one what it has.

    A runtime is a machine of an env driver saved under a name: used as an environment when
    an `-e` names it, and moved off down its `fallback` -- other runtimes, each
    `<driver>:<name>` -- where it cannot hold one.
    """

    def kinds(self) -> list[str]:
        """Every driver an environment can be put on, as `-e` spells each, `local` first."""
        from hmz.flows import EnvDriverKind

        return [kind.value for kind in EnvDriverKind]

    def all(self, driver: str = "") -> list[Runtime]:
        """Every machine, or one driver's: by driver, then by name.

        Reads `machines` in `settings.toml` with transparent fallback to deprecated `runtimes`.
        """
        from hmz.daemon._internal import settings
        from hmz.daemon._internal.model.kinds import ENV_DRIVER_ID

        table = settings.machines_in()
        kinds = sorted(
            kind for kind in table if ENV_DRIVER_ID.match(kind) and kind != "local"
        )
        found: list[Runtime] = []
        for kind in kinds:
            if driver and kind != driver:
                continue
            for called, said in sorted(table[kind].items(), key=lambda one: one[0]):
                if not machines.NAMED.match(called):
                    continue
                one = _read_machine(kind, called, said)
                if one is not None:
                    found.append(one)
        return found

    def find(self, driver: str, name: str) -> Runtime | None:
        """The machine of that driver under that name, or None."""
        from hmz.daemon._internal import settings
        from hmz.daemon._internal.model.kinds import ENV_DRIVER_ID

        if (
            not ENV_DRIVER_ID.match(driver)
            or driver == "local"
            or not machines.NAMED.match(name)
        ):
            return None
        said = settings.machines_in().get(driver, {}).get(name)
        return _read_machine(driver, name, said) if said is not None else None

    def saved(self, driver: str, name: str) -> bool:
        """Whether one is written down under that name, whether or not it reads.

        Raises:
          ValueError: If the driver is no env driver's id, or the name is not one a
            machine may have -- which is what asks it of a name before it is made.
        """
        from hmz.daemon._internal import settings
        from hmz.daemon._internal.model.kinds import ENV_DRIVER_ID

        if not ENV_DRIVER_ID.match(driver):
            raise ValueError(f"{driver!r} is not an env driver's id")
        called = machines.named(name)
        return called in settings.machines_in().get(driver, {})

    def new(
        self,
        driver: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        auto: bool = False,
    ) -> Runtime:
        """One machine, checked by its driver's `Config`, and written nowhere.

        Args:
          driver: The driver's id.
          name: What it is to be called.
          config: Its settings as its driver's `Config` reads them, but its name: what is
            left out is as the `Config` defaults it.
          workdir: Where an `-e` naming it with no workdir works, or "".
          fallback: The machines it falls back to, each `<driver>:<name>`.
          auto: Whether this machine opts in to automatic selection (default False).

        Returns:
          It, its config as it was given, for :meth:`add` or :meth:`write`.

        Raises:
          ValueError: For a name, a workdir, a fallback or an auto value no machine may have;
            a driver there is none of, or that cannot be loaded; or a config its `Config` does
            not take, saying why in its words.
        """
        from hmz.flows import EnvError

        if type(auto) is not bool:
            raise ValueError(f"{name}: auto cannot be {auto!r}")
        given = dict(config or {})
        if taken := sorted({"driver", "name", *machines.HUMANIZE} & set(given)):
            raise ValueError(f"say {', '.join(taken)} beside the config, not in it")
        # What is Humanize's own first, which no driver is asked about.
        machines.new(driver, name, workdir=workdir, fallback=list(fallback), auto=auto)

        async def validating(host: Host) -> dict[str, Any]:
            return await host.validate({**given, "name": name})

        try:
            _hosted(driver, validating)
        except EnvError as why:
            raise ValueError(str(why)) from why
        # Kept as it was given, which the `Config` read: not as the `Config` dumps it, which
        # may spell a field otherwise than it reads one, or mask a secret.
        return machines.new(
            driver, name, **given, workdir=workdir, fallback=list(fallback), auto=auto
        )

    def add(self, runtime: Runtime) -> Runtime:
        """Writes a new machine down.

        Raises:
          ValueError: If there is one of that driver under that name already.
          OSError: If it cannot be written.
        """
        if self.find(runtime.driver, runtime.name) is not None:
            raise ValueError(
                f"{runtime.driver} runtime {runtime.name!r} already exists"
            )
        return self.write(runtime)

    def write(self, runtime: Runtime) -> Runtime:
        """Writes a machine down under `machines.<driver>.<name>`, migrating legacy `runtimes`.

        Raises:
          OSError: If it cannot be written.
        """
        from hmz.daemon._internal import settings

        self.saved(runtime.driver, runtime.name)
        entry = runtime.entry()

        def change(held: dict[str, Any]) -> None:
            target = settings.migrate_machines(held)
            if not isinstance(target.get(runtime.driver), dict):
                target[runtime.driver] = {}
            cast("dict[str, Any]", target[runtime.driver])[runtime.name] = entry

        settings.changes(change)
        return runtime

    def remove(self, driver: str, name: str) -> bool:
        """Remove a machine, migrating legacy `runtimes` to `machines`.

        Returns whether there was one to remove.

        Raises:
          ValueError: If the driver or the name is not one there could be.
        """
        from hmz.daemon._internal import settings

        if not self.saved(driver, name):
            return False
        found: list[bool] = []

        def change(held: dict[str, Any]) -> None:
            target = settings.migrate_machines(held)
            kept = target.get(driver)
            if isinstance(kept, dict):
                found.append(name in kept)
                cast("dict[str, Any]", kept).pop(name, None)

        settings.changes(change)
        return any(found)

    def drivers(self) -> list[Described]:
        """Every env driver a runtime may be written down for, and what one of it is made of.

        Every driver found but `local` -- the machine hmz runs on, which has no runtimes --
        by id: what its `hmz.toml` says, and what the driver says of its `Config`. Each is
        asked at once, and a driver that cannot be loaded is described all the same,
        saying why.
        """
        from hmz.runtime.envdriving.finding import drivers

        found = [one for one in drivers().drivers if one.id != "local"]

        async def describing() -> list[Described]:
            return list(await asyncio.gather(*(_described(one) for one in found)))

        return sorted(_on_a_thread(describing), key=lambda one: one.id)

    def discovered(
        self, driver: str, source: str | os.PathLike[str] | None = None
    ) -> list[dict[str, Any]]:
        """The runtimes an env driver finds set up on this machine, each its settings.

        Args:
          driver: The driver's id.
          source: Where it is to look, as it reads it -- for ssh, an ssh config file --, or
            None for where it looks by default.

        Returns:
          Each runtime's settings, its name under `name`; none for a driver that finds none.

        Raises:
          OSError: If the driver cannot be found or started, or failed looking.
        """
        from hmz.flows import EnvError

        where = os.fspath(source) if source is not None else ""

        async def finding(host: Host) -> list[dict[str, Any]]:
            if "discover" not in await host.can():
                return []
            return await host.discover(where)

        try:
            return _hosted(driver, finding)
        except EnvError as why:
            raise OSError(str(why)) from why

    def discover(
        self, driver: str, source: str | os.PathLike[str] | None = None
    ) -> list[Discovered]:
        """The runtimes an env driver finds set up on this machine, and which are saved.

        Each as the driver says to save it, by name, in the order it found them: what
        `runtimes.set` would be given to save it as a runtime of its own.

        Args:
          driver: The driver's id.
          source: Where it is to look, as it reads it, or None for where it looks by default.

        Raises:
          OSError: If the driver cannot be found or started, or failed looking.
        """
        found: list[Discovered] = []
        for one in self.discovered(driver, source):
            name = str(one.get("name") or "")
            config = {
                key: value
                for key, value in one.items()
                if key not in ("name", "driver", *machines.HUMANIZE)
            }
            found.append(
                Discovered(
                    name,
                    config,
                    bool(name) and self.find(driver, name) is not None,
                )
            )
        return found

    def imports(
        self,
        driver: str,
        source: str | os.PathLike[str] | None = None,
        names: Iterable[str] | None = None,
        *,
        update: bool = False,
    ) -> list[Runtime]:
        """Writes a runtime down for each one an env driver finds set up on this machine.

        Which are written, and over what, is the store's to say
        (:func:`hmz.coganchor.machines.store.imports`).

        Args:
          driver: The driver's id.
          source: Where it is to look, or None for where it looks by default.
          names: The ones to import, each by its name or -- for an ssh host -- its `Host`,
            or None for every one.
          update: Whether to write over one an import made already.

        Returns:
          What was written, in the order they were found.

        Raises:
          ValueError: If `names` names one that was not found, or the source is under a home
            there is none of.
          OSError: If one cannot be written, or the driver failed looking.
        """
        from hmz.coganchor.machines import store

        if source is not None:
            machines.expanded(os.fspath(source), "the source")
        found = self.discovered(driver, source)
        return store.imports(driver, found, names, update=update)

    def check(self, runtime: Runtime, seconds: float = CHECKING) -> Checked:
        """Asks a runtime what it has, waiting at most so long for it to answer.

        Its driver's own `check`, as this process holds it, given what the runtime is
        written down as -- its config, its name under `name` -- and read the same way
        whatever the driver (:func:`checked`).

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
            return checked(_hosted(runtime.driver, checking))
        except TimeoutError:
            return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
        except (EnvError, ValueError, OSError, RuntimeError) as error:
            return Checked(reached=False, said=str(error))


def _read_machine(driver: str, name: str, said: object) -> Runtime | None:
    """One machine read back from settings, or None where nothing readable is there."""
    if not isinstance(said, dict):
        return None
    fields = {
        str(key): value
        for key, value in cast("dict[Any, Any]", said).items()
        if key not in ("driver", "name")
    }
    try:
        return machines.new(driver, name, **fields)
    except ValueError:
        return None


def checked(said: Check) -> Checked:
    """What a driver's `Check` says a runtime has, read the same way for every driver.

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


async def _described(found: Driver) -> Described:
    """One driver found, as :meth:`Runtimes.drivers` describes it."""
    from hmz.runtime.envdriving.hosting import hosted

    said = found.manifest
    schema: dict[str, Any] | None = None
    can: frozenset[str] = frozenset()
    error = ""
    try:
        host = hosted(found)
        can = await asyncio.wait_for(host.can(), DESCRIBING)
        schema = await asyncio.wait_for(host.schema(), DESCRIBING)
    except TimeoutError:
        error = f"it did not answer within {DESCRIBING:g}s"
    except Exception as why:  # noqa: BLE001 -- one driver's failure is said beside it
        error = str(why) or type(why).__name__
    return Described(
        id=found.id,
        name=said.name,
        description=said.description,
        source=found.origin,
        env_mixins=tuple(said.driver.env_mixins),
        pool=said.driver.pool,
        here_default=said.driver.here_default,
        schema=schema,
        discovers="discover" in can,
        addresses=said.driver.address is not None or "address" in can,
        error=error,
    )


def _on_a_thread[T](asking: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Awaits something on a loop of its own, on a thread of its own.

    So that it is the same from a thread a loop runs on as from any other.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(1, thread_name_prefix="hmz-runtimes") as pool:
        return pool.submit(asyncio.run, asking()).result()


def _hosted[T](driver: str, asking: Callable[[Host], Awaitable[T]]) -> T:
    """Asks the env driver of an id something, from a thread that may wait.

    Raises:
      EnvUnavailable: If no driver of that id is found, or it cannot be loaded.
      EnvError: What the driver raised.
    """
    from hmz.flows import EnvUnavailable
    from hmz.runtime.envdriving.finding import named, project
    from hmz.runtime.envdriving.hosting import hosted

    try:
        found = named(driver)
    except OSError as why:
        raise EnvUnavailable(f"the env driver {driver} cannot be found: {why}") from why
    if found is None:
        if sources := project("env-driver", driver):
            raise EnvUnavailable(sources[0].why)
        raise EnvUnavailable(f"there is no env driver {driver}")
    host = hosted(found)

    async def asked() -> T:
        return await asking(host)

    return _on_a_thread(asked)
