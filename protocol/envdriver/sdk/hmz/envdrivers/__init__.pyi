# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""The env driver API: the module an env driver is written against.

Only user, flowverse and built-in packages are active, in that order. Sources under
`.hmz/envdrivers/` are metadata only. Use `hmz driver env install PATH` to
install an independent copy and reinstall after edits.

An env driver is the object an `hmz.toml` of `type = "env-driver"` names by its
`[driver] object = "MODULE:ATTR"`, the module a dotted path from the package's root: an
instance satisfying `EnvDriver`, or a class whose instance made with no arguments does.
Its `id` is the driver `-e <id>@<runtime>/<path>` names. hmz imports it into a process of
its own Python driver host, one for each process of hmz's that opens environments of it --
the daemon, a flow runner, called the owner here -- the first time the owner asks something
of it: the package's root and the site its `dependencies` are installed into go last on the
module path, after hmz's own, and a driver whose top-level module is already imported from
elsewhere is refused (`EnvUnavailable`). One instance is made per process, and every method
of it but `CanDeclareUnfenced.unfenced` is called on one event loop there, on a thread of its
own: concurrently, and never from another loop. What it raises of the four errors below
reaches the caller as that error, a subclass of one as the nearest of the four, with its
message; anything else as an `EnvError` saying what it was. What a driver prints goes to the
standard error of its process, which ends once the owner does.

What crosses between hmz and the driver -- every argument and result of the methods
below but `OpenRequest.progress` and the streams of `CanExec.exec` -- is a pydantic model,
or a list of them, which reads back from `model_dump_json()` with `model_validate_json()` as
itself: a `Sandbox` is read again from what the driver set of it, and its `handle` is all
the bridge is handed.

A machine is one set of settings of a driver, `machines.<id>.<machine>` in
settings.toml, validated as the driver's `EnvDriver.config` with `name` set to
`<machine>`. Its `model_json_schema()` is the form a machine is edited in, drawn by the
keys `hints` puts in each field's `json_schema_extra`.

`hmz.envdrivers.__all__` lists exactly the names below. Importing it imports no
other module of hmz's; the four errors are its own, and the owner raises to a flow the class
of `hmz.flows` of the same name.
"""

from collections.abc import AsyncIterable, Awaitable, Callable, Mapping, Sequence
from typing import Literal, Protocol, TypeAlias, runtime_checkable

import pydantic
from pydantic.json_schema import SkipJsonSchema

__all__ = [
    "NEEDS",
    "CanAddress",
    "CanDeclareUnfenced",
    "CanDiscover",
    "CanExec",
    "CanSweep",
    "Check",
    "Config",
    "EnvConnectionError",
    "EnvDriver",
    "EnvError",
    "EnvUnavailable",
    "OpenRequest",
    "Progress",
    "ResourceUnmet",
    "Resources",
    "Sandbox",
    "Sink",
    "hints",
]

class EnvError(Exception):
    """An environment failed; itself for any failure no subclass names."""

class EnvUnavailable(EnvError):  # noqa: N818
    """The machine is gone, or the workdir does not exist."""

class EnvConnectionError(EnvError, ConnectionError):
    """The machine, or the platform it is on, cannot be reached."""

class ResourceUnmet(Exception):  # noqa: N818
    """The machine has not left what was asked of it. No `EnvError`."""

NEEDS: frozenset[str]
"""Exactly `{"ptrace"}`: every word `OpenRequest.needs` may hold.

`ptrace`: the machine's processes may trace each other's (a container is given
`CAP_SYS_PTRACE` and a seccomp profile allowing `ptrace` and `pidfd_getfd`).
"""

Progress: TypeAlias = Callable[[str], None]  # noqa: UP040 -- as the runtime spells it
"""Called with one line, no newline, about how bringing a machine up goes."""

Sink: TypeAlias = Callable[[bytes], Awaitable[None]]  # noqa: UP040 -- as the runtime spells it
"""Awaited with each chunk of a command's output, in order, none empty."""

def hints(
    *,
    label: str | None = None,
    order: int | None = None,
    secret: bool = False,
    file: bool = False,
    textarea: bool = False,
    advanced: bool = False,
) -> dict[str, pydantic.JsonValue]:
    """A `json_schema_extra` for a `Config` field saying how it is drawn.

    Holds each argument given that is not None or False, under its own name, and nothing
    else. `label`: shown instead of the field's name. `order`: fields with one come first,
    ascending, the rest after them in declaration order. `secret`: the value is masked and
    never sent back to a reader of the settings. `file`: the value is a path on the machine
    of the reader. `textarea`: the value is text of many lines. `advanced`: the field is for
    rare needs, and a form may keep it out of sight until it is asked for or holds a value
    other than its default.
    """

class Config(pydantic.BaseModel):
    """The settings of one runtime of a driver; a driver subclasses it.

    Frozen; a key no field declares is refused (`extra="forbid"`). `name` is the
    runtime's name, set by hmz from where the settings are kept and `readOnly` in the
    schema; a stored `name` is overwritten.
    """

    name: str

class Resources(pydantic.BaseModel):
    """What a machine has or was given; frozen, every amount `>= 0`.

    `cpu_count` logical CPUs (default 1), `memory` bytes, `gpu_count` GPUs, `gpu_memory`
    bytes of the smallest of those GPUs (0 with none or where unknown).
    """

    cpu_count: int
    memory: int
    gpu_count: int
    gpu_memory: int

class OpenRequest(pydantic.BaseModel):
    """What a role asks of the machine `EnvDriver.open` brings up for it; frozen.

    `name`: unique to the role of the run, what `open` is idempotent by. `machine`: the
    machine's name (also accepts the legacy `runtime` input alias during construction and
    validation, always serializing as `machine`). `role`: the flow's role, "" for the run's
    workspace. `workdir`: absolute or `~/...` on the machine. `cpu_count`, `memory` (bytes),
    `gpu_count`, `gpu_memory` (bytes per GPU): `>= 0`, 0 for not asked, which is no limit
    rather than a limit of 0. `image`: "" for the machine's own. `needs`: words of `NEEDS`;
    any other is refused. `labels`: marks to add to the machine where the platform has marks.
    `progress`: called back with lines while `open` runs, or None; excluded from `model_dump`,
    its JSON and its JSON Schema, and None in what `model_validate_json` reads.
    """

    name: str
    machine: str
    role: str
    workdir: str
    cpu_count: int
    memory: int
    gpu_count: int
    gpu_memory: int
    image: str
    needs: frozenset[Literal["ptrace"]]
    labels: Mapping[str, str]
    progress: SkipJsonSchema[Progress | None]

class Sandbox(pydantic.BaseModel):
    """A machine `EnvDriver.open` brought up; frozen.

    `handle`: everything `close` and `exec` need to find the machine, in any process of the
    driver. `target`: how coganchor reaches it, one of its target spellings -- `local`
    (this machine, reached without coganchor), `ssh://`, `docker://`, `apple-container://`,
    `slurm://`, `exec://` -- or, from a driver that is a `CanExec`, `exec` alone: the machine
    reached through `python -EPm hmz.envdrivers.bridge`, whose `exec://` target hmz spells and
    answers in its place; from any other driver it is an `EnvError`. `workdir`: absolute or
    `~/...` on the machine; an absolute one answering a `~/...` request says where `~` is, every
    path under the request's taken to be under it. `resources`: what it was given (default
    `Resources()`); an amount the driver leaves unset (absent from
    `model_dump(exclude_unset=True)` of what `open` answered) is what hmz finds the machine to
    have once reached. `managed`: whether `close` takes it
    down (default True); an agent anchored to a managed machine works in a mirror of its
    own, kept with the environment under `${XDG_STATE_HOME}/hmz/envs/mirrors/` and deleted with it.
    `mirrored`: whether an agent anchored to an unmanaged machine works in such a mirror too,
    rather than at the workdir's own path (default False). `path`: directories put ahead of
    the target's resolved `PATH` for native CLIs, in order, each absolute or `~`/`~/...`
    without `:` or control characters (default empty).
    """

    handle: str
    target: str
    workdir: str
    resources: Resources
    managed: bool
    mirrored: bool
    path: tuple[str, ...]

class Check(pydantic.BaseModel):
    """What `EnvDriver.check` found; frozen.

    `ok`: a machine can be brought up now. `message`: one line, "" by default.
    `resources`: what the runtime may hand out all told, or None (default) where unknown.
    `details`: what else was found, by name, JSON values (default empty); hmz's
    `runtimes.check` answers `version` (string), `short`, `gpus`, `usable` (or null),
    `runtimes`, `nodes` (lists of strings) and `home` (string) from it, and ignores any other.
    """

    ok: bool
    message: str
    resources: Resources | None
    details: dict[str, pydantic.JsonValue]

@runtime_checkable
class EnvDriver[C: Config](Protocol):
    """An env driver: `isinstance(obj, EnvDriver)` is True for one with all four members.

    The members are `config`, `open`, `close` and `check`.

    hmz may call any method concurrently with any other for different names. Cancelling a
    call is how hmz gives up on it; a cancelled `open` must leave nothing running that
    `close` of the same name or `sweep` would not find. An exception other than those
    named is reported to the flow as `EnvError` with its message -- but one from
    `CanDeclareUnfenced.unfenced`, which is read as None.
    """

    config: type[C]
    """The `Config` subclass a runtime of this driver is validated as."""

    async def open(self, config: C, req: OpenRequest) -> Sandbox:
        """Brings up a machine for `req`, or answers the one already up under `req.name`.

        May wait as long as the platform does (a queue), calling `req.progress` meanwhile.

        Raises:
            ResourceUnmet: The runtime has not, or has no longer, what is asked; the
                message names each amount short and, where known, who holds it.
            EnvUnavailable: No machine can be had from the runtime.
            EnvConnectionError: What the runtime names cannot be reached.
        """

    async def close(self, sandbox: Sandbox) -> None:
        """Takes down a machine with `managed` True; leaves one with `managed` False running.

        Idempotent: closing a machine already gone returns normally.
        """

    async def check(self, config: C) -> Check:
        """Whether the runtime is usable; brings nothing up, and answers rather than raises."""

@runtime_checkable
class CanSweep[C: Config](Protocol):
    """A driver that may also be asked to sweep a runtime."""

    async def sweep(self, config: C) -> None:
        """Takes down the machines of the runtime that dead runs left, and no other.

        Those are the ones runs of this user's on this host left when their process died.
        """

@runtime_checkable
class CanDiscover[C: Config](Protocol):
    """A driver that may also be asked for runtimes set up already on this machine."""

    async def discover(self, source: str = "") -> list[C]:
        """The runtimes found, each with the `name` it is offered to be kept under.

        `source` is where to look, as the driver reads it -- for ssh, an ssh config
        file -- and "" for where it looks by default. hmz passes it only where somebody
        named one, so a driver that looks in one place alone may take no argument.
        """

@runtime_checkable
class CanAddress[C: Config](Protocol):
    """A driver that may also reach a machine nobody saved a runtime for.

    `-e <id>@[<address>]/<path>` names such a machine where the package's `[driver]
    address`, a regular expression, matches the whole address; hmz refuses brackets after
    the id of a driver whose package says none.
    """

    async def address(self, address: str) -> C:
        """The runtime `address` is, `name` "": opened as a saved runtime would be.

        Raises:
            EnvUnavailable: `address` is not one of this driver.
        """

@runtime_checkable
class CanDeclareUnfenced[C: Config](Protocol):
    """A driver that may also say, of a runtime, that its machines cannot fence.

    Asked of a runtime whose machines are not this one: before any of them is up, where the
    runtime is written down, and as each session is placed on one -- for a machine named in
    brackets only then, of the config `CanAddress.address` read it as. Humanize refuses an
    agent held to a restricted permission on a runtime answering True: a chat before its
    machine is brought up where that can be told then (a machine named in brackets, and a
    workdir that may be `/`, are told as the chat is placed there); a session as it is placed
    there, before that machine is asked anything (an epic's environments are brought up as
    it starts, a pool's as it acquires); and an epic as it starts, where every place
    elsewhere its role may work answers True and this machine cannot hold the agent either,
    which a check predicts as `start`. The driver may be made only to be
    asked, so its making should be cheap; one whose `dependencies` are not installed yet is
    not made to be asked, and declares nothing until they are.
    """

    def unfenced(self, config: C) -> bool | None:
        """Whether no machine of the runtime can fence what an agent runs there.

        True where none can; False where every one can; None where it is not known.

        Pure: reads nothing but `config`, does no I/O, does not block, is not a coroutine,
        and may be asked from any thread -- unlike every other member here, which hmz
        awaits on the driver's loop. Answering True or False promises that no sandbox of the
        runtime answers `local`: a driver whose sandboxes may answer `local` answers None.
        An exception, or any other value, is read as None.
        """

@runtime_checkable
class CanExec(Protocol):
    """A driver whose machines hmz runs commands on through it, its `Sandbox.target` `exec`.

    Each command is run by `python -EPm hmz.envdrivers.bridge`, which loads the driver into
    a process of its own and calls `exec` there.
    """

    async def exec(
        self,
        handle: str,
        argv: Sequence[str],
        stdin: AsyncIterable[bytes],
        stdout: Sink,
        stderr: Sink,
    ) -> int:
        """Runs `argv`, by no shell, on the machine `handle` names, and answers its status.

        Reads `stdin` to its end as the command's input, and awaits `stdout` and `stderr`
        with its output as it comes, every chunk before returning. A command a signal ended
        answers 128 plus the signal's number. Cancelled, it kills the command on the machine
        before the cancellation propagates.

        Raises:
            EnvUnavailable: The machine is gone.
            EnvConnectionError: The machine cannot be reached.
        """
