"""The environments a flow's agents work in, and what a flow may ask of each.

An environment is a working directory on a machine: this one, one reached over ssh, a
container started for it on a docker daemon, a docker swarm or Apple's `container` on this Mac,
the node of a job held for it on a Slurm cluster, or whatever else an env driver installed
brings one up on.
A flow declares the environments it needs as an :class:`EnvCollection`, one role apiece, and
says what it will do in each by the mixins the role's type carries::

    class Repo(Env, ShellEnvMixin, FilesEnvMixin, GitWorktreeEnvMixin): ...

    class Envs(EnvCollection):
        repo: Repo

The flow is then handed an environment that can do exactly that and nothing more: a
`derive_worktree` on an environment declared without :class:`GitWorktreeEnvMixin` raises
:class:`~hmz.flows.CapabilityNotGranted` whatever the machine could do.

Everything here is a protocol for a type checker. What a flow is handed at run time is the
runtime's own object, shaped however is fastest, and answers to these structurally.
:class:`EnvDriverKind` is written in :mod:`hmz.model.kinds`, where a frontend names it
without the flow API, and is the very class found here: a driver's id, which any env driver
package may have.
"""

from __future__ import annotations

from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    NamedTuple,
    Protocol,
    Self,
    SupportsIndex,
    overload,
)

from ._internal.kinds import EnvDriverKind
from .collecting import RoleCollection
from .engine import registered

if TYPE_CHECKING:
    import pathlib
    from collections.abc import Generator, Iterator, Sequence
    from types import TracebackType

__all__ = [
    "AcceleratedEnvMixin",
    "AcceleratedEnvPoolMixin",
    "Acquiring",
    "AppleContainerEnv",
    "AppleContainerEnvPool",
    "BashEnvMixin",
    "CPUEnvMixin",
    "CPUEnvPoolMixin",
    "ComputeEnvMixin",
    "ComputeEnvPoolMixin",
    "Deriving",
    "DockerEnv",
    "DockerEnvPool",
    "DriverEnv",
    "DriverEnvPool",
    "Env",
    "EnvCollection",
    "EnvDriverKind",
    "EnvPool",
    "EnvPoolCollection",
    "ExecResult",
    "FilesEnvMixin",
    "GPUEnvMixin",
    "GPUEnvPoolMixin",
    "GitEnvMixin",
    "GitWorktreeEnvMixin",
    "ImageEnvMixin",
    "LocalEnv",
    "Machine",
    "MemoryEnvMixin",
    "MemoryEnvPoolMixin",
    "RepoEnvMixin",
    "RewindableEnvMixin",
    "ScratchDirEnvMixin",
    "SequenceNotStr",
    "ShellEnvMixin",
    "SlurmEnv",
    "SlurmEnvPool",
    "SshEnv",
    "SshEnvPool",
    "SubdirEnvMixin",
    "SwarmEnv",
    "SwarmEnvPool",
    "TemporaryClonedDirEnvMixin",
    "WorkspaceEnvMixin",
    "current_env",
]


class SequenceNotStr[T](Protocol):
    """A sequence that is not a `str`.

    What an argv is typed as. A `str` is a `Sequence[str]` of its characters, so a script
    passed where an argv was meant would type-check as one; `str.__contains__` takes only a
    `str`, which is what keeps it from matching the `__contains__` here. Lists and tuples of
    strings match.
    """

    @overload
    def __getitem__(self, index: SupportsIndex, /) -> T: ...
    @overload
    def __getitem__(self, index: slice, /) -> Sequence[T]: ...
    def __contains__(self, value: object, /) -> bool: ...
    def __len__(self) -> int: ...
    def __iter__(self) -> Iterator[T]: ...
    def index(self, value: Any, start: int = 0, stop: int = ..., /) -> int: ...
    def count(self, value: Any, /) -> int: ...
    def __reversed__(self) -> Iterator[T]: ...


class Machine(Protocol):
    """A machine an environment is on, without its workdir.

    Two are equal and hash-equal by canonical `(machine_id, uid)` identity, so distinct
    routes to the same host or container under the same `uid` compare equal. Every
    environment derived on a machine is on the same one, and each container is a machine of
    its own. The machine of an environment on the machine hmz runs on is that machine.
    """

    def __eq__(self, other: object, /) -> bool: ...

    def __hash__(self) -> int: ...


class Env(Protocol):
    """A working directory on a machine, as a flow is handed one."""

    default_env: ClassVar[str | None] = None

    @property
    def available(self) -> bool:
        """Whether the machine can be reached and the workdir exists, as last seen."""
        ...

    @property
    def machine(self) -> Machine:
        """The machine this environment is on, without its workdir."""
        ...

    @property
    def workdir(self) -> pathlib.PurePosixPath:
        """The directory on that machine that commands run in and relative paths are under.

        Absolute, or `~/...` for one under the home directory of whoever ssh logs in as.
        """
        ...

    async def release(self) -> None:
        """Lets go of an environment the flow made: one it acquired or derived.

        An acquired one goes back to its pool, its workdir and its machine with it; a
        temporary copy or a scratch directory is removed, as `destroy_temp_clone` and
        `destroy_scratch` would; a subdirectory or a worktree is left where it is. The flow
        uses it no more after. Releasing one twice does nothing.

        Raises:
          CapabilityNotGranted: For an environment the flow was handed rather than made,
            which is not the flow's to let go of.
        """
        ...

    def __enter__(self) -> Self:
        """Makes this the default environment until the block is left.

        A turn given no `env` inside the block works here, and so does a flow called inside
        it, granted nothing on it. Blocks nest; leaving one restores the default it found.

        Returns:
          This environment.
        """
        ...

    def __exit__(self, *exc: object) -> None:
        """Restores the default environment the block was entered with."""
        ...


def current_env() -> Env:
    """The default environment: where a turn given no `env` works, at this point of the flow.

    The environment of the innermost open `with env:` block of this flow call, or else the
    one the call inherited -- its caller's default when it was called, or the epic's
    workspace for the top call. An inherited one is granted no mixin.

    Returns:
      The environment.

    Raises:
      FlowRuntimeError: Outside every flow call.
    """
    return registered().current_env()


class EnvCollection(RoleCollection[Env]):
    """The environments a flow declares, one attribute per role.

    Subclassed to declare roles, each typed as `Env` or a subclass carrying mixins::

        class Envs(EnvCollection):
            repo: Repo
            scratch: Env | None = None

    A role annotated `X | None = None` may be left out by whoever runs the flow, and reads
    as `None` then; `NotRequired[X]` says the same, as collections declared it before.
    """


# ------------------------------------------------------------------------------- the pools


class Acquiring[E: Env](Protocol):
    """An environment being acquired from a pool: awaited, or entered with `async with`.

    A coroutine, all of `collections.abc.Coroutine`: awaited, it is the environment, the
    flow's to `release`; driven by `send` and `throw`, likewise; closed before it is done, it
    acquires nothing. Entered instead, it is the same environment, released when the block is
    left however it is left. Nothing is acquired until it is first awaited, driven or
    entered, and it is awaited or entered once.
    """

    def __await__(self) -> Generator[Any, Any, E]: ...

    def send(self, value: Any, /) -> Any: ...

    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any: ...

    def close(self) -> None: ...

    async def __aenter__(self) -> E: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


class Deriving[E](Protocol):
    """An environment being derived: awaited, or entered with `async with`.

    A coroutine, all of `collections.abc.Coroutine`, as :class:`Acquiring` is: awaited or
    driven, it is the environment derived; closed before it is driven, it derives nothing.
    Entered instead, it is the same environment, released (:meth:`Env.release`) when the
    block is left however it is left. It is awaited or entered once.
    """

    def __await__(self) -> Generator[Any, Any, E]: ...

    def send(self, value: Any, /) -> Any: ...

    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any: ...

    def close(self) -> None: ...

    async def __aenter__(self) -> E: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


class EnvPool[E: Env](Protocol):
    """Where a flow acquires environments of one type as it goes, each its own machine.

    Declared as a role of an :class:`EnvPoolCollection`, typed as a subclass of
    `EnvPool[E]` for an `E` that is an `Env` subclass other than `LocalEnv`. `E`'s mixins say
    what each environment acquired can do, and its resource attributes the least each has;
    the pool's own resource mixins cap what one acquire, and every acquire not yet released
    together, may ask for::

        class Bench(Env, ShellEnvMixin, GPUEnvMixin):
            gpu_count = 1

        class Benches(EnvPool[Bench], GPUEnvPoolMixin):
            max_gpu_count = 8
            total_gpu_count = 32

        class Pools(EnvPoolCollection):
            benches: Benches
    """

    def acquire(
        self,
        *,
        cpu_count: int | None = None,
        memory: int | None = None,
        gpu_count: int | None = None,
        gpu_memory: int | None = None,
    ) -> Acquiring[E]:
        """A fresh environment of the pool's type, with an empty workdir of its own.

        Each amount left out is what `E` declares; one given is at least that and at most
        the pool's cap for one acquire. Where what is held already, and this, would go over
        a total cap, the acquire waits for a release -- for as long as the budget lets it.

        Args:
          cpu_count: The fewest logical CPUs it is to have.
          memory: The least memory, in bytes.
          gpu_count: The fewest GPUs.
          gpu_memory: The least memory of each GPU, in bytes.

        Returns:
          The environment being acquired, to await or enter.

        Raises:
          ValueError: If an amount is under what `E` declares, over the pool's cap for one
            acquire, or over a total cap on its own.
          ResourceUnmet: If the machine it is put on has less than was asked for, and no
            runtime it falls back to has it.
          EnvError: If no machine could be brought up for it.
        """
        ...


class EnvPoolCollection(RoleCollection["EnvPool[Any]"]):
    """The pools a flow declares, one attribute per role.

    Subclassed to declare roles, each typed as an `EnvPool` subclass::

        class Pools(EnvPoolCollection):
            benches: Benches

    A pool role is filled the way an environment role is, `-e benches=slurm@cluster` naming
    where its environments are brought up; the two kinds of role share one set of names.
    """


class CPUEnvPoolMixin(Protocol):
    """Caps how many CPUs a pool's environments may ask for.

    Attributes:
      max_cpu_count: The most one acquire may ask for; None for no cap.
      total_cpu_count: The most every environment held at once may ask for together.
    """

    max_cpu_count: ClassVar[int | None] = None
    total_cpu_count: ClassVar[int | None] = None


class MemoryEnvPoolMixin(Protocol):
    """Caps how much memory a pool's environments may ask for, in bytes.

    Attributes:
      max_memory: The most one acquire may ask for; None for no cap.
      total_memory: The most every environment held at once may ask for together.
    """

    max_memory: ClassVar[int | None] = None
    total_memory: ClassVar[int | None] = None


class GPUEnvPoolMixin(Protocol):
    """Caps how many GPUs, and how large, a pool's environments may ask for.

    Attributes:
      max_gpu_count: The most GPUs one acquire may ask for; None for no cap.
      total_gpu_count: The most every environment held at once may ask for together.
      max_gpu_memory: The most memory per GPU one acquire may ask for, in bytes. Memory
        per GPU adds up to nothing across environments, so has no total.
    """

    max_gpu_count: ClassVar[int | None] = None
    total_gpu_count: ClassVar[int | None] = None
    max_gpu_memory: ClassVar[int | None] = None


# ------------------------------------------------------------------------------ the mixins


class CPUEnvMixin(Protocol):
    """Declares how many CPUs an environment must have for the role.

    On an environment a flow is handed, `cpu_count`, `memory`, `gpu_count` and `gpu_memory` are
    what its machine has, whether its role declares them or not: 1 CPU, and 0 of the others,
    where that is not known.

    Attributes:
      cpu_count: The fewest logical CPUs the machine may have.
    """

    cpu_count: ClassVar[int] = 1
    #: Its name before; still read.
    _cpu_count: ClassVar[int] = 1


class MemoryEnvMixin(Protocol):
    """Declares how much memory an environment must have for the role.

    Attributes:
      memory: The least memory the machine may have, in bytes.
    """

    memory: ClassVar[int] = 0
    #: Its name before; still read.
    _memory: ClassVar[int] = 0


class GPUEnvMixin(Protocol):
    """Declares how many GPUs, and how large, an environment must have for the role.

    Attributes:
      gpu_count: The fewest GPUs the machine may have.
      gpu_memory: The least memory each of them may have, in bytes.
    """

    gpu_count: ClassVar[int] = 1
    #: Its name before; still read.
    _gpu_count: ClassVar[int] = 1
    gpu_memory: ClassVar[int] = 0
    #: Its name before; still read.
    _gpu_memory: ClassVar[int] = 0


class ImageEnvMixin(Protocol):
    """Declares what a container for the role is started from.

    Said of a docker, swarm or Apple container environment only: one on this machine or over
    ssh is the machine it is, and the image says nothing of it. The image needs `/bin/sh` on
    Linux, x86-64 or aarch64, and nothing else: no Python, no sshd and no install of Humanize,
    whose `coganchor` is copied in and is what reaches into it.

    Attributes:
      image: The image, as `docker run` takes it; "" for the provider's own, or
        `python:3.12-slim` where that says none either.
    """

    image: ClassVar[str] = ""
    #: Its name before; still read.
    _image: ClassVar[str] = ""


class SubdirEnvMixin(Protocol):
    """Lets a flow work in a directory under the workdir, on the same machine."""

    def derive_subdir(
        self,
        *,
        subdir: pathlib.PurePosixPath | str,
    ) -> Deriving[Self]:
        """An environment on the same machine whose workdir is a directory under this one's.

        Args:
          subdir: Where, relative to this workdir. It is created if missing, with the
            directories above it, inside this environment's workspace, which is the new
            one's: links on the way are followed as :class:`FilesEnvMixin` says, and one at
            `subdir` itself only to a directory that is there.

        Returns:
          The environment, filling this one's role and granted what this one was.

        Raises:
          ValueError: If `subdir` is absolute or climbs out of this workdir.
          EnvPermissionDenied: If a link on the way leads out of the workspace.
          EnvError: If the directory could not be made.
        """
        ...


class ExecResult(NamedTuple):
    """How a command ended: its exit status, and what it wrote, decoded as UTF-8.

    A tuple, so `code, out, err = await env.exec(...)` reads it as before.
    """

    returncode: int
    stdout: str
    stderr: str


class ShellEnvMixin(Protocol):
    """Lets a flow run programs in the environment, with variables of its own.

    What :meth:`setenv` sets or unsets is the environment's alone, laid over the machine's
    own variables for every later :meth:`exec` and `shell`, through whichever flow call the
    environment is handed to. An environment derived from it starts with a copy, and
    neither sees what the other changes after. They are not kept across a resumption, and
    an agent's turn on the machine does not get them.
    """

    async def exec(
        self,
        argv: SequenceNotStr[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the spec's, and the environment's to enforce
        check: bool = False,
    ) -> ExecResult:
        """Runs one program in the workdir, and waits for it.

        Args:
          argv: The program and its arguments, run as they are with no shell between.
          timeout: How many seconds it may take, or 0 for as long as it takes.
          check: Whether an exit status other than 0 raises.

        Returns:
          Its exit status, and what it wrote on stdout and on stderr.

        Raises:
          EnvCommandFailed: If `check` and it exited with a status other than 0.
          EnvCommandTimeout: If it ran past `timeout`. It has been killed.
          EnvError: If it could not be started at all.
        """
        ...

    async def getenv(self, name: str) -> str | None:
        """The value :meth:`exec` would give a program for a variable.

        Args:
          name: The variable.

        Returns:
          Its value, or None where it would be unset.

        Raises:
          ValueError: If `name` is empty or holds `=` or NUL.
          EnvError: If the machine could not be asked.
        """
        ...

    async def environ(self) -> dict[str, str]:
        """Every variable :meth:`exec` would give a program, the environment's over the machine's.

        Raises:
          EnvError: If the machine could not be asked.
        """
        ...

    async def setenv(self, name: str, value: str | None) -> None:
        """Gives a variable a value in every later :meth:`exec`, or unsets it there.

        Args:
          name: The variable.
          value: Its value, or None to unset it, the machine's own value included.

        Raises:
          ValueError: If `name` is empty or holds `=` or NUL, or `value` holds NUL.
        """
        ...


class BashEnvMixin(ShellEnvMixin, Protocol):
    """Lets a flow run bash scripts in the environment as well as programs.

    `exec` takes a string as well as an argv, and runs it as `bash -c` would, in the workdir:
    same timeout, same answer, same exceptions as a program. A string `exec` on an
    environment declared without this is a type error, and raises
    :class:`~hmz.flows.CapabilityNotGranted` at run time.

    The machine needs `bash` on its PATH: a flow declaring this for an environment on one
    without is refused, with :class:`~hmz.flows.CapabilityMissing`, before anything
    runs.
    """

    @overload
    async def exec(
        self,
        argv: SequenceNotStr[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the spec's, and the environment's to enforce
        check: bool = False,
    ) -> ExecResult: ...

    @overload
    async def exec(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the spec's, and the environment's to enforce
        check: bool = False,
    ) -> ExecResult: ...

    async def shell(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the spec's, and the environment's to enforce
        check: bool = False,
    ) -> ExecResult:
        """Runs a bash script in the workdir, as `exec` with a string does.

        Raises:
          EnvCommandFailed: If `check` and it exited with a status other than 0.
          EnvCommandTimeout: If it ran past `timeout`. It has been killed.
          EnvError: If bash could not be started.
        """
        ...


class FilesEnvMixin(Protocol):
    """Lets a flow read and write files in the environment.

    A path relative to the workdir stays inside the environment's workspace: its workdir, or
    the workspace of the environment `derive_subdir` made it from. Its `.` and `..` are
    taken as written, a link on the way is followed only while it stays inside -- one with
    an absolute target only where that names the workspace as its path is written -- and a
    path that would lead out is refused. The workspace is the directory at its path at each
    call; on a runtime, the one there at the first such call, held open until the
    environment it is the workspace of -- never one `derive_subdir` made, which shares it --
    is released or destroyed and the calls in flight through it have ended, or until that
    environment is closed or the connection made again; the next such call finds it again.
    An absolute or `~/...` path is the flow's own choice, followed wherever it leads.
    """

    async def read(self, path: str) -> bytes:
        """What a file holds.

        Args:
          path: The file, relative to the workdir, absolute, or `~/...`.

        Returns:
          Its bytes.

        Raises:
          EnvFileNotFound: If there is no such file.
          EnvPermissionDenied: If it may not be read, or it leads out of the workspace.
        """
        ...

    async def write(self, path: str, data: bytes) -> None:
        """Writes a file whole, making the directories above it as needed.

        Args:
          path: The file, relative to the workdir, absolute, or `~/...`.
          data: What it holds afterwards.

        Raises:
          EnvPermissionDenied: If it may not be written, or it leads out of the workspace.
        """
        ...


class RewindableEnvMixin(Protocol):
    """What an environment that can be put back as it was offers: snapshots, and rewinding.

    An interface only. No environment is granted it by itself: a role declares a mixin that
    implements it -- :class:`GitEnvMixin` -- and code that only snapshots and rewinds, whatever
    does it underneath, is written against this.
    """

    async def snapshot(self, name: str | None = None) -> str:
        """Records the workdir as it is now, to rewind to later.

        Args:
          name: What to keep it under, replacing a snapshot already kept under it; None for a
            name of its own.

        Returns:
          The ref to hand :meth:`rewind` to put the workdir back as it is now.
        """
        ...

    async def rewind(self, ref: str) -> None:
        """Puts the workdir back as a ref has it, removing whatever the ref does not have.

        Args:
          ref: What :meth:`snapshot` answered, or another ref the environment knows.
        """
        ...

    async def snapshots(self) -> list[str]:
        """The refs of the snapshots kept, the oldest first."""
        ...


class GitEnvMixin(RewindableEnvMixin, Protocol):
    """Snapshots and rewinds the git worktree the workdir is in, with git.

    The machine needs `git` on its PATH: a flow declaring this for an environment on one
    without is refused, with :class:`~hmz.flows.CapabilityMissing`, before anything
    runs. The workdir needs to be in a git worktree when these are called; it is not made
    one.

    What is snapshotted and rewound is the whole worktree -- a workdir below its top along
    with the rest of it -- and the commit it has checked out and its index. Files git ignores
    are neither recorded nor removed, and nor is a `.hmz/`, in whichever directory, where a
    workspace keeps its own flows: tracked or not, its files stay as they are. A plain
    file named `.hmz` is so only at the top of the repository and of the workdir.
    """

    async def snapshot(self, name: str | None = None) -> str:
        """Records the worktree as it is now, untracked files included, as a commit.

        Nothing the worktree has checked out moves, and neither its index nor its files are
        touched: the commit is kept under `refs/hmz/snapshots/<epic>/<name>` in the repository,
        until something removes it.

        Args:
          name: What to keep it under, as git would take a ref's name, replacing a snapshot
            already kept under it; None for a name of its own.

        Returns:
          `refs/hmz/snapshots/<epic>/<name>`, `<epic>` being the first of its line.

        Raises:
          RewindError: If the workdir is not in a git worktree, the name is not one git can
            keep a ref under, or git would not.
        """
        ...

    async def rewind(self, ref: str) -> None:
        """Puts the worktree back as a ref has it, as `git reset --hard` and `git clean` would.

        A snapshot is put back whole: the commit that was checked out when it was taken, the
        index as it was, and its files -- untracked ones as untracked. Any other commit git
        knows by that ref -- a commit, `HEAD~1`, a branch, a tag -- is checked out with its
        files, the index matching them. Either way the branch checked out, if any, is moved
        to that commit rather than another checked out, files that are neither in it nor
        ignored are removed -- repositories cloned inside too -- and a merge, cherry-pick or
        revert under way is forgotten. What is checked out moves last, so a rewind git
        refuses partway leaves it where it was.

        Args:
          ref: What :meth:`snapshot` answered, or any ref git knows of a commit.

        Raises:
          RewindError: If the workdir is not in a git worktree, git knows no commit by that
            ref, `HEAD` is detached and the snapshot was taken before the first commit, or
            git would not; or if a session of another epic or chat, which it names, has a
            turn open in the worktree, or whether one has is not known: then nothing is
            changed.
        """
        ...

    async def snapshots(self) -> list[str]:
        """The refs of the snapshots kept in the repository, the oldest first.

        Oldest to the second: ones taken within the same second are in the order of their
        names, which for names of the runtime's own is the order they were taken in. Every
        worktree of the repository shares them.

        Raises:
          RewindError: If the workdir is not in a git worktree.
        """
        ...


class GitWorktreeEnvMixin(GitEnvMixin, SubdirEnvMixin, Protocol):
    """Lets a flow check out more worktrees of the git repository the workdir is in.

    A worktree is a git repository too, and a directory under it one as well: this is
    :class:`GitEnvMixin` and :class:`SubdirEnvMixin` besides.

    The machine needs `git` on its PATH: a flow declaring this for an environment on one
    without is refused, with :class:`~hmz.flows.CapabilityMissing`, before anything
    runs.
    """

    def derive_worktree(
        self,
        *,
        ref: str | None = None,
        dir: pathlib.PurePosixPath | str | None = None,  # noqa: A002 -- the spec's name
    ) -> Deriving[Self]:
        """An environment at a new worktree of this repository.

        Args:
          ref: What to check out, detached; None for what this workdir has checked out.
          dir: Where, relative to the workdir or absolute; None for a fresh directory the
            runtime picks.

        Returns:
          The environment, granted what this one was.

        Raises:
          WorktreeError: If the workdir is not in a repository, the ref is not known, or the
            directory is taken.
        """
        ...


class TemporaryClonedDirEnvMixin(SubdirEnvMixin, Protocol):
    """Lets a flow work in a throwaway copy of the workdir.

    Served on every machine, with nothing but `sh` and `cp`. The one copy that needs `git`
    as well is of a workdir that is a linked git worktree, which is made a repository of its
    own: on a machine without git that copy fails, with
    :class:`~hmz.flows.EnvError`, rather than the flow being refused for it.
    """

    def derive_temp_clone(self, id: str) -> Deriving[Self]:  # noqa: A002 -- the spec's name
        """An environment at a temporary copy of the workdir.

        The copy is removed when the flow that made it ends, unless that flow is resumable
        -- then it is kept so the run can pick it up again.

        Args:
          id: Which copy. The same id from the same environment is the same copy, made once.

        Returns:
          The environment, granted what this one was.

        Raises:
          TempCloneBusy: If another environment holds the copy under that id.
        """
        ...

    async def destroy_temp_clone(self, id: str) -> None:  # noqa: A002 -- the spec's name
        """Removes a copy now, and frees its id. Removing one that is not there is a no-op.

        Args:
          id: Which copy.
        """
        ...


class ScratchDirEnvMixin(SubdirEnvMixin, Protocol):
    """Lets a flow keep files in an empty directory beside the workdir, on the same machine."""

    @overload
    def derive_scratch(
        self,
        id: str,
        *,
        as_: None = None,
    ) -> Deriving[Self]: ...

    @overload
    def derive_scratch[T: Env](
        self,
        id: str,
        *,
        as_: type[T],
    ) -> Deriving[T]: ...

    def derive_scratch(
        self,
        id: str,  # noqa: A002 -- the spec's name
        *,
        as_: type[Env] | None = None,
    ) -> Deriving[Any]:
        """An environment at a scratch directory, empty when first made.

        It is removed when the flow that made it ends, unless that flow is resumable. A
        scratch directory is no git repository, so `as_` says what it is instead: an `Env`
        type whose mixins this one was granted, git's aside.

        Args:
          id: Which one. The same id is the same directory.
          as_: Its type, or None for this one's, as before.

        Returns:
          The environment, granted what `as_` declares, or what this one was.

        Raises:
          CapabilityMissing: If `as_` declares a mixin this one was not granted, or a git
            one.
          ScratchError: If it could not be made.
        """
        ...

    async def destroy_scratch(self, id: str) -> None:  # noqa: A002 -- the spec's name
        """Removes a scratch directory now. Removing one that is not there is a no-op.

        Args:
          id: Which one.

        Raises:
          ScratchError: If it could not be removed.
        """
        ...


# ----------------------------------------------------------------------- the common sets


class WorkspaceEnvMixin(ShellEnvMixin, FilesEnvMixin, Protocol):
    """Runs commands in the workdir and reads and writes its files."""


class RepoEnvMixin(WorkspaceEnvMixin, GitEnvMixin, Protocol):
    """A workspace that is a git repository, snapshotted and rewound by git."""


class ComputeEnvMixin(CPUEnvMixin, MemoryEnvMixin, Protocol):
    """Declares how many CPUs, and how much memory, an environment must have."""


class AcceleratedEnvMixin(ComputeEnvMixin, GPUEnvMixin, Protocol):
    """Declares the CPUs, memory and GPUs an environment must have."""


class ComputeEnvPoolMixin(CPUEnvPoolMixin, MemoryEnvPoolMixin, Protocol):
    """Caps the CPUs and memory a pool's environments may ask for."""


class AcceleratedEnvPoolMixin(ComputeEnvPoolMixin, GPUEnvPoolMixin, Protocol):
    """Caps the CPUs, memory and GPUs a pool's environments may ask for."""


# --------------------------------------------------------------------------- the drivers


class DriverEnv(
    Env,
    ShellEnvMixin,
    FilesEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
    Protocol,
):
    """An environment on one env driver, and nowhere else.

    A role typed as a subclass of it setting `driver` to a driver's id takes only that
    driver: another on `-e` is refused before the run starts, a runtime's fallback list skips
    runtimes of other drivers, and a caller passing another driver's environment raises
    :class:`~hmz.flows.CapabilityMissing`. It may be declared only with the machine mixins the
    driver says it serves -- its `hmz.toml`'s `env-mixins` -- and a driver nobody has is
    refused as the flow is read::

        class Box(DriverEnv, GPUEnvMixin):
            driver = "e2b"

    It is granted everything every machine serves.

    Attributes:
      driver: The driver's id, as `-e <id>@<runtime>/<path>` names it.
    """

    driver: ClassVar[str] = ""


class DriverEnvPool[E: DriverEnv](EnvPool[E], Protocol):
    """A pool whose environments are each brought up on one env driver.

    Set `driver` to the driver's id, as on a :class:`DriverEnv`, or leave it to the `E`
    handed out. Its caps are those of the pool mixins it derives from, as far as the driver's
    `pool` lets it: `accelerated` takes :class:`AcceleratedEnvPoolMixin`, `compute`
    :class:`ComputeEnvPoolMixin` alone, and `none` no pool at all.

    Attributes:
      driver: The driver's id, or "" for the one `E` is bound to.
    """

    driver: ClassVar[str] = ""


class LocalEnv(DriverEnv, Protocol):
    """The flow's own execution environment.

    Filled by hmz with the flow's execution environment (`flow_env`), which may be bound
    locally or to a remote machine, and may declare hard requirement mixins and soft default
    preferences.
    """

    driver: ClassVar[str] = ""


class SshEnv(DriverEnv, Protocol):
    """An environment on a machine reached over ssh, and nowhere else."""

    driver: ClassVar[str] = "ssh"


class DockerEnv(DriverEnv, ImageEnvMixin, Protocol):
    """An environment in a container of its own on a docker daemon, and nowhere else."""

    driver: ClassVar[str] = "docker"


class SwarmEnv(DriverEnv, ImageEnvMixin, Protocol):
    """An environment in a container of its own on a docker swarm, and nowhere else."""

    driver: ClassVar[str] = "swarm"


class AppleContainerEnv(DriverEnv, ImageEnvMixin, Protocol):
    """An environment in a container of its own that Apple's `container` runs, and nowhere else.

    It has no GPU, so a role typed as it cannot declare :class:`GPUEnvMixin`.
    """

    driver: ClassVar[str] = "apple-container"


class SlurmEnv(DriverEnv, Protocol):
    """An environment in a job of its own on a Slurm cluster, and nowhere else."""

    driver: ClassVar[str] = "slurm"


class SshEnvPool[E: SshEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    """A pool whose environments are each brought up over ssh."""

    driver: ClassVar[str] = "ssh"


class DockerEnvPool[E: DockerEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    """A pool whose environments are each a container on a docker daemon."""

    driver: ClassVar[str] = "docker"


class SwarmEnvPool[E: SwarmEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    """A pool whose environments are each a container on a docker swarm."""

    driver: ClassVar[str] = "swarm"


class AppleContainerEnvPool[E: AppleContainerEnv](
    DriverEnvPool[E], ComputeEnvPoolMixin, Protocol
):
    """A pool whose environments are each a container Apple's `container` runs."""

    driver: ClassVar[str] = "apple-container"


class SlurmEnvPool[E: SlurmEnv](DriverEnvPool[E], AcceleratedEnvPoolMixin, Protocol):
    """A pool whose environments are each a job on a Slurm cluster."""

    driver: ClassVar[str] = "slurm"
