"""The environments and pools a flow is handed, each reached through the daemon."""

from __future__ import annotations

import asyncio
import base64
import collections.abc
import math
import os
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast

from hmz.flows.envs import (
    BashEnvMixin,
    CPUEnvMixin,
    ExecResult,
    FilesEnvMixin,
    GitEnvMixin,
    GitWorktreeEnvMixin,
    MemoryEnvMixin,
    RewindableEnvMixin,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
)
from hmz.flows.errors import (
    CapabilityMissing,
    CapabilityNotGranted,
    EnvCommandFailed,
    EnvError,
)

from . import link
from .capabilities import capabilities_of, mixins_named, names_of
from .naming import checked_out, id_of, names, path_of, rewound, text
from .nodes import ENTERED
from .typed import env_type

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Generator, Mapping, Sequence
    from types import TracebackType

    from hmz.flows.envs import Env

    from .nodes import Call
    from .roles import PoolRole
    from .typed import EnvType

__all__ = ["EnvView", "MachineView", "Pending", "PoolView"]

#: What a scratch directory is not, whatever the environment it is made in is: a repository.
_NOT_SCRATCH = frozenset((GitEnvMixin, GitWorktreeEnvMixin, RewindableEnvMixin))
#: Each amount an acquire may ask for, and what it is of.
_AMOUNTS = {
    "cpu_count": "CPUs",
    "memory": "bytes of memory",
    "gpu_count": "GPUs",
    "gpu_memory": "bytes of memory per GPU",
}
#: Those of which a machine may well have none.
_GPUS = ("gpu_count", "gpu_memory")
#: What a role has through a mixin, though it asks for none of it.
_DECLARED = {"cpu_count": CPUEnvMixin, "memory": MemoryEnvMixin}


class Pending(collections.abc.Coroutine[Any, Any, "EnvView"]):
    """An environment on its way: awaited for it, or entered to have it until the block ends."""

    __slots__ = ("_coro", "_env", "_make")

    def __init__(self, make: Callable[[], Coroutine[Any, Any, EnvView]]) -> None:
        self._make = make
        self._coro: Coroutine[Any, Any, EnvView] | None = None
        self._env: EnvView | None = None

    def _inner(self) -> Coroutine[Any, Any, EnvView]:
        # Made as it is first asked for, so that one never awaited is no coroutine left over.
        coro = self._coro
        if coro is None:
            coro = self._coro = self._make()
        return coro

    def __await__(self) -> Generator[Any, None, EnvView]:
        return self._inner().__await__()

    def send(self, value: Any, /) -> Any:
        """Runs it on to its next await."""
        return self._inner().send(value)

    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any:
        """Raises in it, where it awaits."""
        coro = self._inner()
        if val is None and tb is None:
            return coro.throw(cast("BaseException", typ))
        return coro.throw(cast("type[BaseException]", typ), val, tb)

    def close(self) -> None:
        """Gives it up."""
        if self._coro is not None:
            self._coro.close()

    async def __aenter__(self) -> EnvView:
        if self._env is not None or self._coro is not None:
            raise RuntimeError("an environment on its way is awaited or entered once")
        self._env = await self._inner()
        return self._env

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._env is not None:
            # Let go of whole though the flow is cancelled as it leaves.
            await asyncio.shield(self._env.releases())


class MachineView:
    """The machine an environment is on, equal to that of any other on the same one."""

    __slots__ = ("_id",)

    def __init__(self, id_: str) -> None:
        self._id = id_

    def __repr__(self) -> str:
        return f"<machine {self._id}>"

    def __eq__(self, other: object) -> bool:
        if type(other) is not MachineView:
            return NotImplemented
        return self._id == other._id

    def __hash__(self) -> int:
        return hash(self._id)


def _variable(name: object) -> None:
    if not isinstance(name, str) or not name or "=" in name or "\0" in name:
        raise ValueError(f"{name!r} is not a variable's name")


def _within(timeout: float) -> float:
    """How long a command is given, as the daemon is told it: 0 for as long as it takes.

    Raises:
      ValueError: It is negative or not a number.
      TypeError: It is nothing to count by.
    """
    if timeout < 0 or math.isnan(timeout):
        raise ValueError(
            f"a timeout is 0 for none or a number of seconds, not {timeout}"
        )
    return 0 if math.isinf(timeout) else float(timeout)


class EnvView:
    """An environment, as the call it was handed to sees it.

    Attributes:
      node: That call.
      id: What the daemon calls it.
      chain: How it was derived, and from what.
    """

    default_env: ClassVar[str | None] = None
    _cpu_count: ClassVar[int] = 1
    _memory: ClassVar[int] = 0
    _gpu_count: ClassVar[int] = 1
    _gpu_memory: ClassVar[int] = 0

    __slots__ = ("_capabilities", "_removes", "_said", "_type", "chain", "id", "node")

    def __init__(
        self, node: Call, said: Mapping[str, Any], type_: EnvType | None = None
    ) -> None:
        """Makes one.

        Args:
          node: The call it is handed to.
          said: Its `EnvHandle`.
          type_: What the role it fills asks for, or None where it fills none.
        """
        self.node = node
        self.id: str = said["env"]
        self.chain: str = said["chain"]
        self._said = said
        self._type = type_
        self._capabilities = mixins_named(said["capabilities"])
        # Whether letting go of it removes something, or gives a machine back.
        self._removes = True

    def __repr__(self) -> str:
        return f"<env {self.role}: {self.chain}>"

    def __getattr__(self, name: str) -> Any:
        # Only what is not found otherwise: what its type says of the machine it is on. None of
        # its own is there yet while it is copied.
        if name.startswith("_"):
            raise AttributeError(name)
        if self._type is not None:
            if name in self._type.amounts:
                return self._type.amounts[name]
            if _DECLARED.get(name) in self._type.declared.__mro__:
                return 0
            if name == "image" or (name == "driver" and self._type.driver is not None):
                return getattr(self._type, name)
        if name in _GPUS:
            # None that it was promised, as on a machine without one.
            return 0
        raise AttributeError(
            f"{type(self).__name__!r} object has no attribute {name!r}"
        )

    def __enter__(self) -> Self:
        ENTERED.set((*ENTERED.get(), self))
        return self

    def __exit__(self, *exc: object) -> None:
        # By what was entered rather than by a token: a block may be left in another context
        # than it was entered in, as one held by an async generator is.
        entered = ENTERED.get()
        for at in range(len(entered) - 1, -1, -1):
            if entered[at] is self:
                ENTERED.set(entered[:at] + entered[at + 1 :])
                return

    @property
    def available(self) -> bool:
        """Whether the machine can be reached and the workdir exists, as last seen."""
        return link.asks("env.status", {"env": self.id})["available"]

    @property
    def machine(self) -> MachineView:
        """The machine it is on, without its workdir."""
        return MachineView(self._said["machine"])

    @property
    def role(self) -> str:
        """The role it fills, or was derived from one filling."""
        return self._said["role"]

    @property
    def workdir(self) -> PurePosixPath:
        """The directory commands run in and relative paths are under."""
        return PurePosixPath(self._said["workdir"])

    def _need(self, mixin: type, what: str) -> None:
        if mixin not in self._capabilities:
            raise CapabilityNotGranted(
                f"{self.role}: {what} needs {mixin.__name__} on the role"
            )
        self.node.check()

    async def _calls(self, method: str, **said: Any) -> dict[str, Any]:
        return await link.calls(method, {"env": self.id, **said})

    async def release(self) -> None:
        """Lets go of an environment the flow made: one it acquired or derived."""
        if self._removes:
            await self.releases()
        else:
            await self.node.run.at_once(self.node, "env.release", {"env": self.id})

    async def releases(self) -> None:
        """Lets go of it as a block is left, which is waited for whatever is let go of."""
        await self._calls("env.release")

    # ------------------------------------------------------------------------- commands

    async def exec(
        self,
        *args: Sequence[str] | str,
        timeout: float = 0,  # noqa: ASYNC109 -- the spec's name
        check: bool = False,
        **named: Sequence[str] | str,
    ) -> ExecResult:
        """Runs a command, or a script with bash."""
        if len(args) + len(named) != 1 or not set(named) <= {"argv", "script"}:
            raise TypeError("exec takes one command: an argv, or a script")
        command = args[0] if args else next(iter(named.values()))
        if isinstance(command, str):
            self._need(BashEnvMixin, "a script exec")
            text(command)
        else:
            self._need(ShellEnvMixin, "exec")
            command = [text(os.fsdecode(one)) for one in command]
            if not command:
                raise ValueError("a command to run is at least a program")
        result = await self._exec(command, timeout)
        if check and result.returncode != 0:
            said = command if isinstance(command, str) else " ".join(command)
            failed = EnvCommandFailed(
                f"{said!r} exited with status {result.returncode}"
            )
            failed.returncode, failed.stdout, failed.stderr = result
            raise failed
        return result

    async def _exec(self, command: list[str] | str, within: float) -> ExecResult:
        what = "script" if isinstance(command, str) else "argv"
        said = await self._calls(
            "env.exec", **{what: command, "timeout": _within(within)}
        )
        return ExecResult(said["returncode"], said["stdout"], said["stderr"])

    async def shell(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the spec's name
        check: bool = False,
    ) -> ExecResult:
        """Runs a script with bash."""
        if not isinstance(script, str):  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
            raise TypeError("shell takes one script, as a string")
        return await self.exec(script, timeout=timeout, check=check)

    async def getenv(self, name: str) -> str | None:
        """The value of a variable a command run here would find, or None for none."""
        _variable(name)
        self._need(ShellEnvMixin, "getenv")
        return (await self._environ()).get(name)

    async def environ(self) -> dict[str, str]:
        """Every variable a command run here would find."""
        self._need(ShellEnvMixin, "environ")
        return await self._environ()

    async def _environ(self) -> dict[str, str]:
        status, out, err = await self._exec(["env", "-0"], 0)
        if status != 0:
            raise EnvError(
                f"{self.role}: `env -0` exited {status} in {self.workdir}: "
                f"{err.strip() or 'nothing said'}"
            )
        variables: dict[str, str] = {}
        for one in out.split("\0"):
            name, equals, value = one.partition("=")
            if equals and name:
                variables[name] = value
        return variables

    async def setenv(self, name: str, value: str | None) -> None:
        """Gives a variable to every command run here from now on, or takes it away."""
        _variable(name)
        if value is not None and (
            not isinstance(value, str)  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
            or "\0" in value
        ):
            raise ValueError(f"the value of {name} is not a string without NUL")
        self._need(ShellEnvMixin, "setenv")
        value = None if value is None else text(value)
        said = {"env": self.id, "name": text(name), "value": value}
        await self.node.run.at_once(self.node, "env.setenv", said)

    # ---------------------------------------------------------------------------- files

    async def read(self, path: str) -> bytes:
        """The bytes of a file."""
        self._need(FilesEnvMixin, "read")
        said = await self._calls("env.read", path=path_of(path))
        return base64.b64decode(said["data"])

    async def write(self, path: str, data: bytes) -> None:
        """Replaces a file with these bytes, making the directories above it."""
        self._need(FilesEnvMixin, "write")
        kept = base64.b64encode(bytes(data)).decode("ascii")
        await self._calls("env.write", path=path_of(path), data=kept)

    # ------------------------------------------------------------------------ snapshots

    async def snapshot(self, name: str | None = None) -> str:
        """Records the worktree as it stands, and answers with the ref it is kept under."""
        self._need(GitEnvMixin, "snapshot")
        named = {} if name is None else {"name": names(name)}
        return (await self._calls("env.snapshot", **named))["ref"]

    async def rewind(self, ref: str) -> None:
        """Puts the worktree back as a snapshot recorded it."""
        self._need(GitEnvMixin, "rewind")
        await self._calls("env.rewind", ref=rewound(ref))

    async def snapshots(self) -> list[str]:
        """The refs of the snapshots there are."""
        self._need(GitEnvMixin, "snapshots")
        return (await self._calls("env.snapshots"))["refs"]

    # ------------------------------------------------------------------------ derived ones

    def _pending(
        self,
        mixin: type,
        what: str,
        said_of: Callable[[], Mapping[str, Any]],
        type_: EnvType | None = None,
    ) -> Pending:
        async def derives() -> EnvView:
            self._need(mixin, what)
            how = said_of()
            said = await link.calls(
                "env.derive",
                {"env": self.id, "how": how},
                undo=lambda made: ("env.release", {"env": made["env"]}),
            )
            made = type(self)(self.node, said, type_ or self._type)
            made._removes = how["kind"] not in ("subdir", "worktree")  # noqa: SLF001
            return made

        return Pending(derives)

    def derive_subdir(self, *, subdir: PurePosixPath | str) -> Pending:
        """An environment at a directory under this one's, made if it is not there."""
        return self._pending(
            SubdirEnvMixin,
            "derive_subdir",
            lambda: {"kind": "subdir", "subdir": path_of(subdir)},
        )

    def derive_worktree(
        self,
        *,
        ref: str | None = None,
        dir: PurePosixPath | str | None = None,  # noqa: A002 -- the spec's name
    ) -> Pending:
        """An environment at a git worktree of this one's repository."""

        def how() -> dict[str, str]:
            said = {"kind": "worktree"}
            if ref is not None:
                said["ref"] = checked_out(ref)
            if dir is not None:
                said["dir"] = path_of(dir)
            return said

        return self._pending(GitWorktreeEnvMixin, "derive_worktree", how)

    def derive_temp_clone(self, id: str) -> Pending:  # noqa: A002 -- the spec's name
        """An environment at a temporary copy of this one's workdir."""
        return self._pending(
            TemporaryClonedDirEnvMixin,
            "derive_temp_clone",
            lambda: {"kind": "temp_clone", "id": id_of(id)},
        )

    def derive_scratch(
        self,
        id: str,  # noqa: A002 -- the spec's name
        *,
        as_: type[Env] | None = None,
    ) -> Pending:
        """An environment at a scratch directory, empty when first made."""

        async def derives() -> EnvView:
            self._need(ScratchDirEnvMixin, "derive_scratch")
            how: dict[str, Any] = {"kind": "scratch"}
            if as_ is not None:
                asked = capabilities_of(as_)
                lacking = asked - (self._capabilities - _NOT_SCRATCH)
                if lacking:
                    raise CapabilityMissing(
                        f"{self.role}: a scratch directory typed {as_.__name__} cannot "
                        f"be {', '.join(names_of(lacking))}: it is no git repository, "
                        "and has only what its environment was granted"
                    )
                how["capabilities"] = names_of(asked)
            return await self._pending(
                ScratchDirEnvMixin,
                "derive_scratch",
                lambda: {**how, "id": id_of(id)},
                None if as_ is None else env_type(as_),
            )

        return Pending(derives)

    async def destroy_temp_clone(self, id: str) -> None:  # noqa: A002 -- the spec's name
        """Removes a temporary copy now."""
        self._need(TemporaryClonedDirEnvMixin, "destroy_temp_clone")
        await self._calls("env.destroy", kind="temp_clone", id=id_of(id))

    async def destroy_scratch(self, id: str) -> None:  # noqa: A002 -- the spec's name
        """Removes a scratch directory now."""
        self._need(ScratchDirEnvMixin, "destroy_scratch")
        await self._calls("env.destroy", kind="scratch", id=id_of(id))


class PoolView:
    """A pool, as the call it was handed to sees it.

    Attributes:
      node: That call.
      id: What the daemon calls it.
    """

    default_env: ClassVar[str | None] = None

    __slots__ = ("_role", "_said", "id", "node")

    def __init__(self, node: Call, said: Mapping[str, Any], role: PoolRole) -> None:
        self.node = node
        self.id: str = said["pool"]
        self._said = said
        self._role = role

    def __repr__(self) -> str:
        return f"<pool {self._said['role']}>"

    def acquire(
        self,
        *,
        cpu_count: int | None = None,
        memory: int | None = None,
        gpu_count: int | None = None,
        gpu_memory: int | None = None,
    ) -> Pending:
        """A fresh environment of the pool's type, with an empty workdir of its own."""
        given = (cpu_count, memory, gpu_count, gpu_memory)
        role, env = self._said["role"], self._role.env.type
        amounts: dict[str, int] = {}
        for (name, what), asked in zip(_AMOUNTS.items(), given, strict=True):
            floor = env.amounts.get(name, 0)
            amount = cast("object", floor if asked is None else asked)
            if isinstance(amount, bool) or not isinstance(amount, int):
                raise TypeError(f"{role}: {amount!r} {what} is not a whole number")
            if amount < floor:
                raise ValueError(
                    f"{role}: {amount} {what} asked for, and each of its environments "
                    f"needs {floor}"
                )
            cap, total = self._said["max"].get(name), self._said["total"].get(name)
            if cap is not None and amount > cap:
                raise ValueError(
                    f"{role}: {amount} {what} asked for, and one acquire may ask for "
                    f"{cap} at most"
                )
            if total is not None and amount > total:
                raise ValueError(
                    f"{role}: {amount} {what} asked for, and every environment held at "
                    f"once may ask for {total} together"
                )
            amounts[name] = amount

        async def acquires() -> EnvView:
            self.node.check()
            said = await link.calls(
                "pool.acquire",
                {"call": self.node.id, "pool": self.id, "amounts": amounts},
                undo=lambda made: ("env.release", {"env": made["env"]}),
            )
            # What it was acquired with, which may be more than the least its type declares.
            held = {name: amount for name, amount in amounts.items() if amount}
            return EnvView(self.node, said, env._replace(amounts=held))

        return Pending(acquires)
