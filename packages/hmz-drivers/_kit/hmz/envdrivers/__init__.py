"""What an env driver is: the interface every kind of machine an environment is put on implements.

An env driver is what `-e <driver>@<runtime>/<path>` names before its `@`: the kind of
machine an environment of a run is brought up on -- this machine, an ssh host, a container on
a docker daemon, a job on a Slurm cluster, or a sandbox of any platform somebody writes one
for. It is shipped the way a flow is, as a directory or an archive whose root holds an
`hmz.toml` of `type = "env-driver"`, and its `[driver] object` names the object written
here::

    format = "0"
    type = "env-driver"
    id = "docker"
    name = "Docker"
    dependencies = ["e2b>=1.5"]          # optional
    [driver]
    object = "docker_driver:DockerDriver"
    env-mixins = ["image", "gpu"]        # what of an env role it can meet
    pool = "accelerated"                 # accelerated | compute | none
    here-default = false

The object is an :class:`EnvDriver`: an instance of a class that has its methods, or a class
whose instance made with no arguments is one. Whatever opens environments of it -- the daemon,
a run -- starts a process for the driver (:mod:`hmz.drivers`), which imports it after Humanize
on the module path, makes one of it, and calls every method of that one but `unfenced` on a loop
of its own (:mod:`hmz.drivers.envdriving.hosting`). What crosses between them -- every argument
and every result below but a callback -- is a pydantic model that reads back from its JSON as
itself: a sandbox is read again from what its driver set alone, and its handle is all the bridge an
`exec` target runs through is handed.

What a driver does is the lifecycle of one machine and no more. :meth:`EnvDriver.open`
brings a machine up for a role of a run -- or finds the one it brought up under that name --
and says how coganchor reaches it, as a :class:`Sandbox` whose `target` is any target
coganchor reads: `local`, `ssh://…`, `docker://…`, `apple-container://…`, `slurm://…`, or
`exec://…` for a platform reached only through :meth:`CanExec.exec`. Files, commands and
terminals there are coganchor's, the same on every driver. :meth:`EnvDriver.close` takes it
down, :meth:`CanSweep.sweep` takes down what a run that died left behind, and
:meth:`EnvDriver.check` says whether a runtime is usable, as the settings page's check does.

A runtime -- the `<runtime>` after the `@` -- is one set of settings of a driver, kept under
`machines.<driver>.<runtime>` and read as the driver's :class:`Config`, whose JSON Schema is
the form the terminal interface and the page draw for it.

The errors a driver raises are written here, and what a flow catches is the one of `hmz.flows`
of the same name: :class:`ResourceUnmet` for a machine short of what the role asks,
:class:`EnvUnavailable` for a machine that cannot be had, :class:`EnvConnectionError` for one
that cannot be reached. Importing this imports no other module of Humanize's.

Accounting what a runtime hands out between the runs sharing it is :mod:`hmz.envdrivers.sharing`'s.
"""

from __future__ import annotations

from collections.abc import (
    AsyncIterable,
    Awaitable,
    Callable,
    Mapping,
    Sequence,
)
from typing import Literal, Protocol, TypeAlias, runtime_checkable

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
)
from pydantic.json_schema import (
    SkipJsonSchema,  # noqa: TC002 -- pydantic reads it at run time
)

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


class EnvUnavailable(EnvError):  # noqa: N818 -- the name a flow knows it by
    """The machine is gone, or the workdir does not exist."""


class EnvConnectionError(EnvError, ConnectionError):
    """The machine, or the platform it is on, cannot be reached."""


class ResourceUnmet(Exception):  # noqa: N818 -- the name a flow knows it by
    """The machine has not left what was asked of it. No `EnvError`."""


#: What a role may need of a machine besides amounts, each a word of :attr:`OpenRequest.needs`.
#: `ptrace`: its processes may trace each other -- what a harness supervised there needs to
#: borrow each command's descriptors, and a container is not given by default.
NEEDS = frozenset({"ptrace"})

#: What :attr:`OpenRequest.progress` is called with: one line about how bringing the machine
#: up goes -- a queue position, an image being pulled -- shown to whoever waits on it.
Progress: TypeAlias = Callable[[str], None]  # noqa: UP040 -- see Sink

#: What :meth:`CanExec.exec` writes a command's output to: awaited with each chunk as it comes.
# Not `type Sink = ...`: stubtest reads an alias of a `Callable` made that way as no alias.
Sink: TypeAlias = Callable[[bytes], Awaitable[None]]  # noqa: UP040


def hints(
    *,
    label: str | None = None,
    order: int | None = None,
    secret: bool = False,
    file: bool = False,
    textarea: bool = False,
    advanced: bool = False,
) -> dict[str, JsonValue]:
    """How a field of a :class:`Config` is drawn in a form, as its `json_schema_extra`.

    Each hint given lands in the field's JSON Schema under its own name; one not given, or
    False, is left out::

        class SSHConfig(Config):
            host: str = Field(json_schema_extra=hints(label="Host", order=0))
            key: str = Field(default="", json_schema_extra=hints(label="Identity", file=True))

    Args:
      label: What the field is called in the form, over its name.
      order: Where it comes in the form: lower first, and fields without one after those
        with one, in the order the model declares them.
      secret: Whether its value is a secret: drawn masked, and never shown back.
      file: Whether its value is a path on this machine: drawn with a way to pick a file.
      textarea: Whether its value is text of many lines: drawn as a box of them.
      advanced: Whether it is for rare needs: kept out of sight by a form until somebody asks
        for it, or it holds a value other than its default.
    """
    said: dict[str, JsonValue] = {}
    if label is not None:
        said["label"] = label
    if order is not None:
        said["order"] = order
    said |= {
        name: True
        for name, on in (
            ("secret", secret),
            ("file", file),
            ("textarea", textarea),
            ("advanced", advanced),
        )
        if on
    }
    return said


class Config(BaseModel):
    """One runtime of a driver: what is kept under `machines.<driver>.<runtime>`.

    A driver subclasses it with the fields a runtime of its sets -- a host, an endpoint, a
    partition, a limit -- each given a default where a runtime may leave it out, and each
    given :func:`hints` where the form should draw it otherwise than by its name and type.
    Its JSON Schema, `model_json_schema()`, is the form, and validating a runtime's settings
    against it is how they are read: a key the model does not declare is refused, so a
    misspelt setting is said rather than ignored.

    Attributes:
      name: The runtime's name, the `<runtime>` after the `@`: given by Humanize from where
        the settings are kept, never by the user in them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(default="", json_schema_extra={"readOnly": True})


class Resources(BaseModel):
    """What a machine has, or what a role is given of one.

    Attributes:
      cpu_count: Logical CPUs.
      memory: Memory, in bytes.
      gpu_count: GPUs.
      gpu_memory: Memory of the smallest of those GPUs, in bytes; 0 with none, or where
        nothing says.
    """

    model_config = ConfigDict(frozen=True)

    cpu_count: int = Field(default=1, ge=0)
    memory: int = Field(default=0, ge=0)
    gpu_count: int = Field(default=0, ge=0)
    gpu_memory: int = Field(default=0, ge=0)


class OpenRequest(BaseModel):
    """What a role of a run asks of the machine :meth:`EnvDriver.open` brings up for it.

    Each amount is 0 where the role asks for none, which is not a limit of 0: a driver that
    gives a machine hard limits gives it none of that kind.

    Attributes:
      name: The machine's own name, unique to this role of this run: what `open` is
        idempotent by -- asked again under one name, it answers with the same machine.
      machine: The machine it is brought up from, as :attr:`Config.name` says it (also
        accepts the legacy `runtime` input alias during construction and validation,
        serializing as `machine`).
      role: The flow's role it is for, or "" for the run's own workspace.
      workdir: The directory on the machine the environment works in, as the user wrote it
        after the machine: absolute, or `~/…` for under the home of whoever the machine
        runs commands as.
      cpu_count: CPUs the role asks for.
      memory: Bytes of memory it asks for.
      gpu_count: GPUs it asks for.
      gpu_memory: Bytes of memory each of those GPUs must have.
      image: The image the role asks the machine be started from, or "" for the machine's
        own; meaningful to a driver that starts machines from images alone.
      needs: What the machine must allow besides amounts, each a word of :data:`NEEDS`.
      labels: What to mark the machine with, where the driver can mark it, besides what it
        marks it with itself.
      progress: Called with a line at a time about how bringing it up goes, or None for
        nobody listening. Called on the thread the driver is called on.
    """

    model_config = ConfigDict(frozen=True, populate_by_name=True)

    name: str
    machine: str = Field(validation_alias=AliasChoices("machine", "runtime"))
    role: str = ""
    workdir: str = ""
    cpu_count: int = Field(default=0, ge=0)
    memory: int = Field(default=0, ge=0)
    gpu_count: int = Field(default=0, ge=0)
    gpu_memory: int = Field(default=0, ge=0)
    image: str = ""
    needs: frozenset[Literal["ptrace"]] = frozenset()
    labels: Mapping[str, str] = Field(default_factory=dict[str, str])
    progress: SkipJsonSchema[Progress | None] = Field(default=None, exclude=True)


class Sandbox(BaseModel):
    """A machine :meth:`EnvDriver.open` brought up, and how coganchor reaches it.

    Attributes:
      handle: What the driver knows the machine by: all :meth:`EnvDriver.close` and
        :meth:`CanExec.exec` are given, so it must say all they need -- a container's
        name and the daemon it is on, a job's id and its cluster -- even to a process of
        the driver other than the one that opened it.
      target: How coganchor reaches the machine, as any of its targets is spelled:
        `local`, `ssh://…`, `docker://…`, `apple-container://…`, `slurm://…`, or `exec://…`.
        `local` is this machine, reached without coganchor. A driver that is a
        :class:`CanExec` may answer `exec` alone, for its machine to be reached through
        :mod:`hmz.envdrivers.bridge`, whose `exec://` target Humanize spells in its place.
      workdir: The directory on the machine the environment works in, absolute or `~/…`.
      resources: What the machine was given, as a flow's resource mixins read it: each amount
        it sets; one it leaves unset -- a CPU count where the machine was given no limit --
        is what the machine is found to have once it is reached.
      managed: Whether Humanize brought the machine up and so takes it down on close; False
        for one the machine names, which close leaves running.
      mirrored: Whether an agent anchored to a machine the driver did not bring up still
        works in a mirror of its own, kept here with the environment and removed with it, as
        one anchored to a machine it brought up always does -- rather than at the path the
        workdir has on the machine. What a machine whose files may be this machine's own at
        the same paths needs -- a running container holding a directory of this one -- where
        a mirror at that path would be the directory itself.
      path: Directories put ahead of the target's resolved `PATH` for native CLIs, in order,
        each absolute or `~`/`~/...` without `:` or control characters.
    """

    model_config = ConfigDict(frozen=True)

    handle: str
    target: str
    workdir: str
    resources: Resources = Resources()
    managed: bool = True
    mirrored: bool = False
    path: tuple[str, ...] = ()

    @field_validator("path")
    @classmethod
    def _path(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for entry in value:
            valid_root = entry == "~" or entry.startswith(("/", "~/"))
            if not valid_root or set(entry) & set(':\n\r\0"'):
                raise ValueError(
                    f"invalid target path {entry!r}; expected an absolute or ~/ path "
                    "without a colon"
                )
        return value


class Check(BaseModel):
    """Whether a runtime is usable, as :meth:`EnvDriver.check` found it.

    Attributes:
      ok: Whether a machine can be brought up from it now.
      message: One line saying what was found, or why it is not usable.
      resources: What it may hand out all told, where it could be asked; None where not.
      details: What else was found, each by name, for whoever shows the check: the settings
        page shows `version` (the platform's own, as a string), `short` (what the runtime is
        to hand out and has not got, a list of lines), `gpus` (every GPU listed, by id),
        `usable` (those of them that answer, or null where nobody could ask), `runtimes`
        (what a machine may be run under, the default first), `home` (the login's home) and
        `nodes` (the hosts that may take a machine), and reads past anything else.
    """

    model_config = ConfigDict(frozen=True)

    ok: bool
    message: str = ""
    resources: Resources | None = None
    details: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])


@runtime_checkable
class EnvDriver[C: Config](Protocol):
    """A kind of machine environments are brought up on: what `[driver] object` names.

    Every method may be called concurrently with any other, for different names, and must
    be cancellable: a cancelled `open` leaves nothing running that a later `close` or
    `sweep` would not find.

    Attributes:
      config: The :class:`Config` subclass a runtime of this driver is read as.
    """

    config: type[C]

    async def open(self, config: C, req: OpenRequest) -> Sandbox:
        """Brings a machine up for a role, or finds the one brought up under its name.

        Idempotent by `req.name`: asked again under a name it already brought a machine up
        under, it answers with that machine. It may take as long as the machine takes to come
        -- a job waiting in a queue -- saying how it goes through `req.progress`.

        Args:
          config: The runtime to bring it up from.
          req: What the role asks.

        Returns:
          The machine.

        Raises:
          ResourceUnmet: If the runtime has not got what the role asks, or not left;
            the message names what is short and who holds it.
          EnvUnavailable: If no machine can be had from the runtime.
          EnvConnectionError: If what the runtime names cannot be reached.
        """
        ...

    async def close(self, sandbox: Sandbox) -> None:
        """Takes a machine `open` brought up down, or leaves one it did not bring up be.

        Idempotent: a machine already gone is closed.

        Args:
          sandbox: What `open` answered with.
        """
        ...

    async def check(self, config: C) -> Check:
        """Says whether a runtime is usable, and what it may hand out.

        Brings nothing up and raises nothing for a runtime that is not usable: that is what
        the answer says.

        Args:
          config: The runtime.
        """
        ...


@runtime_checkable
class CanSweep[C: Config](Protocol):
    """A driver that can take down what runs that died left on a runtime."""

    async def sweep(self, config: C) -> None:
        """Takes down every machine this user's runs left on a runtime whose run is gone.

        Never one a run still going holds; :func:`hmz.envdrivers.sharing.stale` tells them
        apart by their labels.

        Args:
          config: The runtime.
        """
        ...


@runtime_checkable
class CanDiscover[C: Config](Protocol):
    """A driver that can find runtimes already set up on this machine, to offer as new ones."""

    async def discover(self, source: str = "") -> list[C]:
        """The runtimes found -- the hosts of an ssh config, say -- each named.

        Args:
          source: Where to look, as the driver reads it -- another ssh config file, say --,
            or "" for where it looks by default. Humanize passes it only where somebody
            named one, so a driver that looks in one place alone may take no argument.

        Returns:
          Each runtime, its :attr:`Config.name` what it would be kept under.
        """
        ...


@runtime_checkable
class CanAddress[C: Config](Protocol):
    """A driver that can reach a machine no runtime was saved for, written in brackets.

    `-e <id>@[<address>]/<path>` names such a machine, where the package's `[driver]
    address` says what an address may be -- `[user@]host[:port]` for ssh -- as a regular
    expression the whole of it must match. Humanize hands the address to :meth:`address`,
    and opens what it answers as it opens a saved runtime.
    """

    async def address(self, address: str) -> C:
        """The runtime an address is, as though somebody had saved it.

        Args:
          address: What was written between the brackets, which `[driver] address` matched.

        Returns:
          The runtime, its :attr:`Config.name` "".

        Raises:
          EnvUnavailable: If it is not an address of this driver.
        """
        ...


@runtime_checkable
class CanDeclareUnfenced[C: Config](Protocol):
    """A driver that can say that a runtime's machines cannot fence.

    What an agent held to a permission runs on another machine is held there by a fence that
    machine puts up: around its CLI where the CLI runs there, around the commands it runs
    where it is supervised from here. A runtime none of whose machines can put one up -- a
    platform that gives no process what a fence is made of -- says so here, so that Humanize
    refuses such an agent there before that machine is asked anything: a chat before its
    machine is brought up where that can be told then (a machine named in brackets, and a
    workdir that may be `/`, are told as the chat is placed there), a session as it is
    placed there, and an epic as it starts where no place elsewhere can hold the agent and
    nor can this machine.
    """

    def unfenced(self, config: C) -> bool | None:
        """Whether no machine of a runtime can fence what an agent runs there.

        Asked of a runtime whose machines are not this one, before any of them is up where
        the runtime is written down, and as each session is placed on one -- for a machine
        named in brackets only then, of the config `address` read it as. Answering True or
        False promises that no sandbox of it answers `local`, and a driver whose sandboxes may
        answer `local` answers None. It reads nothing but `config`: no I/O, nothing that
        blocks, and it is not a coroutine; it may be asked from any thread. An exception, or
        anything but True, False or None, is read as None.

        Args:
          config: The runtime.

        Returns:
          True where no machine of it can; False where every one can; None where it is not
          known.
        """
        ...


@runtime_checkable
class CanExec(Protocol):
    """A driver whose machines no command line reaches, whose commands it runs itself.

    Its :attr:`Sandbox.target` is `exec`, which Humanize spells as an `exec://` target whose
    prefix is :mod:`hmz.envdrivers.bridge`: coganchor reaches the machine by running that
    bridge, which loads the driver into a process of its own and calls this method.
    """

    async def exec(
        self,
        handle: str,
        argv: Sequence[str],
        stdin: AsyncIterable[bytes],
        stdout: Sink,
        stderr: Sink,
    ) -> int:
        """Runs a command on a machine, streaming what it reads and writes.

        Args:
          handle: The machine, as :attr:`Sandbox.handle` said it.
          argv: The command and its arguments, run as they are, by no shell.
          stdin: What it reads, to the end of which it sees the end of its input.
          stdout: Awaited with each chunk of its output as it comes.
          stderr: The same of its error output.

        Returns:
          Its exit status; 128 plus the signal's number for one a signal ended.

        Raises:
          EnvUnavailable: If the machine is gone.
          EnvConnectionError: If it cannot be reached.

        Cancelling it kills the command on the machine before it returns.
        """
        ...
