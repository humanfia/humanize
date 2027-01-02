"""A machine an env driver brings up, as an environment driver does its work on it.

An env driver (:mod:`hmz.envdrivers`) is a package found by
:mod:`hmz.runtime.envdriving.finding`, imported into this process and called on a loop of its
own (:mod:`hmz.runtime.envdriving.hosting`). What it does is the lifecycle of one machine: it
opens one for a role and says how to reach it, as a :class:`~hmz.envdrivers.Sandbox`, and
closes it again. Everything done on the machine in between is Humanize's, and the same as on a
machine of any other driver.

So :class:`DriverMachine` is two things. Brought up the first time anything is asked of it --
as a docker container is -- it asks its driver to take down what runs that died left on its
runtime, where the driver can, and then to open its machine. Where the sandbox's target is
`local`, the machine is this one, and everything is done on it directly (:class:`~.here.Here`),
an agent working there put here too -- which is what the `local` driver's machine always is,
and so a run's own workspace. Anywhere else, the target is a coganchor target, and the machine
is reached as an ssh host is (:class:`~.environing_ssh.SSHMachine`): over an anchor the
coganchor controller opens there, an agent working there put on that anchor. What the machine
has is what the sandbox says it was given, and otherwise what it is found to have; closing the
root driver closes the anchor, and then the sandbox, where the driver brought it up.

A runtime's settings are its config, as the store keeps it under `runtimes.<driver>.<runtime>`
in the settings file without what is Humanize's own -- the runtimes it falls back to and the
workdir it was saved with -- handed to the driver as they are, for the driver's `Config` to read.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import enum
import hashlib
import logging
import posixpath
import re
import shutil
import threading
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from hmz.envdrivers import OpenRequest, Sandbox
from hmz.flows import EnvDriverKind, EnvError

from . import same
from .environing import Resources
from .environing_ssh import SSHMachine
from .here import Here
from .spi import Placement

if TYPE_CHECKING:
    import builtins
    from collections.abc import Mapping, Sequence

    from hmz.runtime.envdriving.finding import Driver
    from hmz.runtime.envdriving.hosting import Host

    from .declaring import EnvRole
    from .environing import Claim, Pty, Running
    from .spi import EnvEntry

__all__ = ["DriverMachine", "settings_of"]

_log = logging.getLogger(__name__)

#: What a machine's own name may hold; anything else in a role's name is dropped from it.
_UNNAMED = re.compile(r"[^a-z0-9-]+")


def settings_of(driver: str, runtime: str) -> dict[str, Any] | None:
    """A runtime's settings, as its driver's `Config` is to read them.

    The store's record of the runtime (:func:`hmz.coganchor.machines.store.find`): its config,
    which is everything kept under its name but what is Humanize's own.

    Args:
      driver: The driver's id.
      runtime: The runtime's name, or "" for none: the driver's defaults.

    Returns:
      Its config, its name under `name`; or None where nothing is kept under that name.
    """
    from hmz.coganchor.machines import store

    if not runtime:
        return {"name": ""}
    found = store.find(driver, runtime)
    return found.settings() if found is not None else None


def _mirrors(name: str) -> Path:
    """Where the agents working on a machine keep their mirrors of it, on this machine.

    Under Humanize's state directory rather than the system's temporary directory, so that
    nobody else here can have made it first; nothing is made here, and it goes with the
    machine.
    """
    from hmz.places import state

    from .environing import ENVS

    return state() / ENVS / "mirrors" / name


#: How long a machine's mirror directory is left holding nothing before it is taken for one a
#: run that died left behind: far longer than an agent takes between being put on a machine
#: and mirroring anything there.
_MIRRORS_IDLE = 3600.0


def _swept_mirrors() -> None:
    """Takes away the mirror directories runs that died left behind, holding nothing.

    A machine's mirrors go with it when it is closed (:meth:`DriverMachine.close`); a run
    that died never closed its machines, and left their directories here. Those that hold no
    file, and have not changed for :data:`_MIRRORS_IDLE`, are taken away -- whichever driver
    their machines were of -- each time a machine is brought up; one that holds a file is
    an agent's still, or somebody's to look at, and is left alone.
    """
    import time

    root = _mirrors("")
    try:
        held = list(root.iterdir())
    except OSError:
        return  # none made yet
    stale = time.time() - _MIRRORS_IDLE
    for one in held:
        try:
            if not one.is_dir() or one.is_symlink() or one.stat().st_mtime > stale:
                continue
            if any(not each.is_dir() for each in one.rglob("*")):
                continue
            shutil.rmtree(one)
        except OSError:
            continue  # taken away meanwhile, or not ours to take: left as it is


#: How long a directory of this machine is looked at, which a server may have.
_LOOKED_WITHIN = 10.0


class _Mirrored(enum.Enum):
    """Where a workspace of a machine no driver says anything of is mirrored here."""

    #: At its own path: it is certain to be another directory than the one there, if any is.
    THERE = enum.auto()
    #: Apart from it, since it may be that one.
    APART = enum.auto()
    #: At its own path, where it is refused as any directory that holds files is: it may be
    #: the one there, and a mirror kept apart would be in it, and hold itself without end.
    NOWHERE = enum.auto()


def _is_under(path: str, root: str) -> bool:
    """Whether `path` is `root` or below it, as they are written."""
    path, root = posixpath.normpath(path), posixpath.normpath(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


async def _looked_here(
    workspace: str, mirrors: str
) -> tuple[same.Another | same.Unknown | same.Seen, bool]:
    """What is at a workspace's path here, and whether the mirrors are kept within it.

    Looked at on a thread nobody waits on at exit, as a server that does not answer would keep
    it: what it does not answer for in time cannot be told.
    """
    loop = asyncio.get_running_loop()
    looked: asyncio.Future[tuple[same.Another | same.Unknown | same.Seen, bool]]
    looked = loop.create_future()

    def looks() -> None:
        said: object = None
        raised: BaseException | None = None
        try:
            said = (same.looks(workspace), same.holds(workspace, mirrors))
        except BaseException as why:  # noqa: BLE001 -- handed to the loop, raised there
            raised = why
        # A loop that gave up on it, and has ended since, is told nothing.
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(_landed, looked, said, raised)

    threading.Thread(target=looks, name="hmz-look", daemon=True).start()
    try:
        return await asyncio.wait_for(asyncio.shield(looked), _LOOKED_WITHIN)
    except (TimeoutError, OSError):
        return same.Unknown(), _is_under(mirrors, workspace)


def _landed(
    looked: asyncio.Future[Any], said: object, why: BaseException | None
) -> None:
    if looked.done():
        return
    if why is not None:
        looked.set_exception(why)
    else:
        looked.set_result(said)


def _named(driver: str, runtime: str, role: str) -> str:
    """A machine's own name, unique to its role of this run, as `open` is idempotent by."""
    import secrets

    said = _UNNAMED.sub("-", f"{runtime or driver}-{role or 'env'}".lower()).strip("-")
    return f"hmz-{said[:40]}-{secrets.token_hex(4)}"


class DriverMachine(SSHMachine):
    """A machine an env driver opens the first time something is asked of it."""

    def __init__(
        self,
        driver: Driver,
        runtime: str,
        config: Mapping[str, Any],
        workdir: PurePosixPath,
        *,
        role: EnvRole | None = None,
        named: str = "",
        address: str = "",
    ) -> None:
        """Initializes a machine that has not been opened.

        Args:
          driver: The driver, as it was found.
          runtime: The runtime's name, "" for none, or an address in brackets.
          config: Its settings, as :func:`settings_of` read them.
          workdir: The directory the environment works in there: absolute, or `~/...`.
          role: What the machine is for, whose resources and image it is opened with; None
            asks for nothing.
          named: The role's name, where there is no role to read it off.
          address: A machine nobody saved, as `-e` wrote it in brackets, whose settings the
            driver is asked for in place of `config` when it is opened; "" for none.
        """
        # A target is known once the machine is open; until then it reaches nothing.
        super().__init__(runtime, f"exec://{driver.id}")
        from hmz.runtime.envdriving.hosting import hosted

        self.driver = EnvDriverKind(driver.id)
        self.provider = runtime
        self.over = f"the {driver.id} driver"
        self.package = driver
        self.host: Host = hosted(driver)
        self.config = dict(config)
        self.address = address
        role_name = role.name if role is not None else named
        self.request = OpenRequest(
            name=_named(driver.id, runtime, role_name),
            # A machine nobody saved is of no runtime, whatever `-e` wrote in brackets.
            runtime="" if address else runtime,
            role=role_name,
            workdir=str(workdir),
            cpu_count=role.cpu_count if role is not None else 0,
            memory=role.memory if role is not None else 0,
            gpu_count=role.gpu_count if role is not None else 0,
            gpu_memory=role.gpu_memory if role is not None else 0,
            image=role.image if role is not None else "",
            # A harness may be put there to supervise what runs in it.
            needs=frozenset({"ptrace"}),
            progress=self._progressed,
        )
        self.identity = f"{driver.id}:{runtime}/{self.request.name}"
        #: What the driver said of the machine, once it is open.
        self.sandbox: Sandbox | None = None
        self._here = Here()
        self._bringing: asyncio.Future[Sandbox] | None = None
        self._mirrors = _mirrors(self.request.name)
        #: The workspaces looked at, and where each is mirrored here.
        self._mirrored: dict[str, _Mirrored] = {}

    # --- bringing it up

    def _progressed(self, line: str) -> None:
        """Logs a line the driver says about how bringing the machine up goes."""
        _log.info("%s: %s", self.identity, line)

    async def _brought_up(self) -> Sandbox:
        """Sweeps the runtime where the driver can, and opens the machine."""
        host = self.host
        if self.address:
            self.config = await host.address(self.address)
        if "sweep" in await host.can():
            await host.sweep(self.config)
        await asyncio.to_thread(_swept_mirrors)
        return await host.open(self.config, self.request)

    async def _up(self) -> Sandbox:
        """The machine, opened where it is not yet, once however many ask at once."""
        box = self.sandbox
        if box is not None:
            return box
        if self.closed:
            raise EnvError(f"the {self.identity} environment was closed")
        opening = self._bringing
        if opening is None:
            opening = asyncio.ensure_future(self._brought_up())
            self._bringing = opening

            def landed(task: asyncio.Future[Sandbox]) -> None:
                if task.cancelled() or task.exception() is not None:
                    if self._bringing is task:
                        self._bringing = None  # asked again, it is tried again
                    return
                box = task.result()
                self.sandbox = box
                if box.target != "local":
                    self.target = box.target
                if box.target == "local":
                    # This machine, whichever driver's: what is held of it -- a temporary
                    # copy taken, a lock on a path -- is held of the one machine.
                    self.identity = self._here.identity
                elif not box.managed:
                    # One the driver did not bring up is the same machine whoever opens
                    # it -- an ssh host two roles name --, and is known by where it is.
                    self.identity = f"{self.driver}:{box.target}"

            opening.add_done_callback(landed)
        return await asyncio.shield(opening)

    def open_now(self) -> Sandbox:
        """Opens the machine before anything is awaited of it, blocking until it is open.

        For a caller that must answer what the machine has and whether its workdir is there
        -- which nothing asks the network for -- before anything else is done with it: those
        are known only of a machine open. Done on a thread of its own, with a loop of its
        own, so that a loop running on this one is no matter; once open, the machine is
        asked on whichever loop asks it. A caller on a loop of its own calls this off it, as
        `asyncio.to_thread` does.

        Returns:
          What the driver said of the machine.

        Raises:
          EnvError: Why it could not be opened, as the driver said it.
          ResourceUnmet: Likewise.
        """
        box = self.sandbox
        if box is not None:
            return box
        import threading
        from concurrent.futures import Future

        opened: Future[Sandbox] = Future()

        def opening() -> None:
            try:
                opened.set_result(asyncio.run(self._up()))
            except BaseException as why:  # noqa: BLE001 -- handed to the caller, raised there
                opened.set_exception(why)

        # A thread nobody waits on at exit: a caller interrupted while it opens is not held
        # until it is open.
        threading.Thread(target=opening, name="hmz-open", daemon=True).start()
        return opened.result()

    async def _local(self) -> bool:
        """Whether the machine, opened, is this one."""
        return (await self._up()).target == "local"

    async def _connected(self) -> Any:
        if await self._local():  # pragma: no cover -- every ask of one here goes there
            raise EnvError(
                f"{self.identity} is this machine, reached without an anchor"
            )
        return await super()._connected()

    async def close(self) -> None:
        """Lets go of the anchor, and closes the machine where the driver brought it up.

        One still being opened is given up -- the driver's open cancelled -- and closed
        if it came up regardless.
        """
        await super().close()
        opening, self._bringing = self._bringing, None
        if opening is not None and not opening.done():
            opening.cancel()
            await asyncio.wait({opening})
        box = self.sandbox
        if (
            box is None
            and opening is not None
            and not opening.cancelled()
            and opening.exception() is None
        ):
            box = opening.result()
        self.sandbox = None
        if box is not None and box.managed:
            await self.host.close(box)
        await asyncio.to_thread(shutil.rmtree, self._mirrors, ignore_errors=True)

    # --- what is known without asking

    def resources(self, *, gpus: bool) -> Resources:
        """What the driver says the machine was given; what it has where it says nothing."""
        box = self.sandbox
        if box is None:
            return Resources()
        given = box.resources if "resources" in box.model_fields_set else None
        said = given.model_fields_set if given is not None else frozenset[str]()
        if given is not None and said >= set(type(given).model_fields):
            return Resources(
                given.cpu_count, given.memory, given.gpu_count, given.gpu_memory
            )
        seen = (
            self._here.resources(gpus=gpus)
            if box.target == "local"
            else super().resources(gpus=gpus)
        )
        if given is None:
            return seen
        # What the driver says it gave, and what the machine is found to have of the rest:
        # a container given no CPU limit has every CPU its host has.
        return Resources(
            given.cpu_count if "cpu_count" in said else seen.cpu_count,
            given.memory if "memory" in said else seen.memory,
            given.gpu_count if "gpu_count" in said else seen.gpu_count,
            given.gpu_memory if "gpu_memory" in said else seen.gpu_memory,
        )

    def has(self, tool: str) -> bool | None:
        box = self.sandbox
        if box is None:
            return None
        return self._here.has(tool) if box.target == "local" else super().has(tool)

    def available(self, workdir: PurePosixPath, *, seen: bool | None) -> bool:
        """Whether the machine is open and its workdir there, as last seen."""
        box = self.sandbox
        if box is None:
            return False
        if box.target == "local":
            return self._here.available(workdir, seen=seen)
        return super().available(workdir, seen=seen)

    def placement(self, workdir: PurePosixPath) -> Placement:
        """Where an agent working in a workdir on it is put: here, or on its anchor."""
        box = self.sandbox
        if box is None or box.target == "local":
            return Placement(self.driver, self.provider, workdir, None)
        from hmz.coganchor.machines import AnchoredConfig

        there = self._there(workdir)
        said = super().placement(there).machine
        on = said.anchor.workspace if isinstance(said, AnchoredConfig) else None
        if isinstance(said, AnchoredConfig) and on is not None and self._apart(on):
            # A machine brought up for this run alone is reached by a target of its own, so a
            # mirror kept between turns under the cache by that target would outlive it: it
            # is kept with the machine instead, and goes when it closes. So is one the
            # driver says must be mirrored apart -- a running container holding this
            # machine's own directory at the same path, whose mirror at that path would be
            # the directory itself -- and one that may be that directory for all that is
            # known: a home both machines have from a server, or this machine reached as
            # another. Any other is mirrored at its own path, where a CLI finds what it kept
            # of a conversation it had there.
            mirror = hashlib.blake2b(on.encode(), digest_size=6).hexdigest()
            said = dataclasses.replace(
                said,
                anchor=dataclasses.replace(
                    said.anchor, shadow=str(self._mirrors / mirror)
                ),
            )
        if box.path and isinstance(said, AnchoredConfig):
            said = dataclasses.replace(
                said,
                anchor=dataclasses.replace(
                    said.anchor,
                    target_paths=(*box.path, *said.anchor.target_paths),
                ),
            )
        return Placement(
            self.driver,
            self.provider,
            there,
            said,
            unfenced=self.host.unfenced(self.config),
        )

    def _apart(self, workspace: str) -> bool:
        """Whether a workspace there is mirrored apart from its own path here."""
        box = self.sandbox
        if box is not None and (box.managed or box.mirrored):
            return True
        mirrored = self._mirrored.get(workspace)
        if mirrored is not None:
            return mirrored is _Mirrored.APART
        # One not looked at may be this machine's own, and hold the mirrors.
        return not _is_under(str(self._mirrors), workspace)

    async def settles(self, workdir: PurePosixPath) -> None:
        """Looks whether a workdir there may be the directory at its path here.

        By reading alone, here and there: a directory's number and its file system. Where they
        are one, or where that cannot be told, an agent here works in a mirror kept apart.
        What one machine says of a workspace holds for as long as the machine is open.

        Raises:
          EnvError: If the machine could not be asked.
        """
        from hmz.coganchor.machines import AnchoredConfig

        box = self.sandbox
        if box is None or box.target == "local" or box.managed or box.mirrored:
            return
        said = self.placement(workdir).machine
        if not isinstance(said, AnchoredConfig) or said.anchor.workspace is None:
            return
        workspace = said.anchor.workspace
        if workspace in self._mirrored:
            return
        mirrored = await self._looked(workspace)
        why = {
            _Mirrored.THERE: None,
            _Mirrored.APART: "what agents here work in is kept apart from it",
            _Mirrored.NOWHERE: (
                "no agent here can work in it, since Humanize's own state is in it"
            ),
        }[mirrored]
        if why is not None:
            _log.warning(
                "%s: %s may be this machine's own directory: %s",
                self.identity,
                workspace,
                why,
            )
        self._mirrored[workspace] = mirrored

    async def _looked(self, workspace: str) -> _Mirrored:
        """Looks where a workspace there is to be mirrored here."""
        here, is_within = await _looked_here(workspace, str(self._mirrors))
        match here:
            case same.Another():
                is_another = True
            case same.Unknown():
                is_another = False
            case same.Seen(at=at, number=number):
                status, out, _ = await self.run(
                    ["/bin/sh", "-c", same.LOOK, "sh", at], PurePosixPath("/")
                )
                is_another = status == 0 and same.is_another(number, out)
        if is_another:
            return _Mirrored.THERE
        return _Mirrored.NOWHERE if is_within else _Mirrored.APART

    def _there(self, path: PurePosixPath) -> PurePosixPath:
        """A path under a `~/...` workdir, under the absolute one the sandbox says it is.

        A driver may say where the workdir it was asked for is -- `~` read as the home of
        this machine's user, whose directory a container holds, rather than the home of the
        user the container runs commands as -- and what it says is what it is. Any other path
        is left as it is, for the machine to read.
        """
        box = self.sandbox
        asked = PurePosixPath(self.request.workdir)
        if box is None or asked.parts[:1] != ("~",):
            return path
        given = PurePosixPath(box.workdir)
        if not given.is_absolute() or not path.is_relative_to(asked):
            return path
        return given / path.relative_to(asked)

    # --- what it takes asking

    async def probe(self) -> None:
        box = await self._up()
        if box.target == "local":
            await self._here.probe()
            return
        await super().probe()

    async def absolute(self, path: PurePosixPath) -> PurePosixPath:
        if await self._local():
            return await self._here.absolute(self._there(path))
        return await super().absolute(self._there(path))

    async def state(self) -> PurePosixPath:
        if await self._local():
            return await self._here.state()
        return await super().state()

    # Either machine's own: one here, or one over the anchor.
    async def start(  # pyright: ignore[reportIncompatibleMethodOverride]
        self,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: Mapping[str, str | None] | None = None,
    ) -> Running:
        if await self._local():
            return await self._here.start(argv, cwd, env)
        return await super().start(argv, cwd, env)

    async def read(
        self, path: PurePosixPath, *, beneath: PurePosixPath | None = None
    ) -> bytes:
        if await self._local():
            return await self._here.read(path, beneath=beneath)
        return await super().read(path, beneath=beneath)

    async def write(
        self, path: PurePosixPath, data: bytes, *, beneath: PurePosixPath | None = None
    ) -> None:
        if await self._local():
            await self._here.write(path, data, beneath=beneath)
            return
        await super().write(path, data, beneath=beneath)

    async def mkdir(
        self, path: PurePosixPath, *, beneath: PurePosixPath | None = None
    ) -> None:
        if await self._local():
            await self._here.mkdir(path, beneath=beneath)
            return
        await super().mkdir(path, beneath=beneath)

    async def is_dir(self, path: PurePosixPath) -> bool:
        if await self._local():
            return await self._here.is_dir(path)
        return await super().is_dir(path)

    async def list(self, path: PurePosixPath) -> builtins.list[EnvEntry]:
        if await self._local():
            return await self._here.list(path)
        return await super().list(path)

    async def stat(self, path: PurePosixPath) -> EnvEntry:
        if await self._local():
            return await self._here.stat(path)
        return await super().stat(path)

    async def rename(self, path: PurePosixPath, to: PurePosixPath) -> None:
        if await self._local():
            await self._here.rename(path, to)
            return
        await super().rename(path, to)

    async def remove(self, path: PurePosixPath) -> None:
        if await self._local():
            await self._here.remove(path)
            return
        await super().remove(path)

    async def pty(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, argv: Sequence[str], cwd: PurePosixPath, *, cols: int, rows: int
    ) -> Pty:
        if await self._local():
            return await self._here.pty(argv, cwd, cols=cols, rows=rows)
        return await super().pty(argv, cwd, cols=cols, rows=rows)

    async def claim(self, path: PurePosixPath) -> Claim | None:
        if await self._local():
            return await self._here.claim(path)
        return await super().claim(path)
