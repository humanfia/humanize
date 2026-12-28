"""A stand-in for a sandbox platform's SDK, shaped after E2B's `AsyncSandbox`, that runs offline.

What `skybox_driver` is written against in place of a real platform's client, so that the
example runs with no account and no network. The platform is a directory, its `endpoint`: each
sandbox one directory under `sandboxes/` there, holding what it was created with and a home of
its own, and the API key it takes the one written in `api-key` there, where there is one. A
command run in a sandbox runs on this machine, under that home, through `sh -c`: what an SDK
whose sandboxes no command line reaches does somewhere else.

Unlike E2B's SDK, whose streams are text, what a command reads and writes here is bytes: a
driver over a real SDK of text streams carries bytes through it some way of its own (base64,
say), since coganchor's protocol is binary.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

__all__ = [
    "AsyncSandbox",
    "AuthenticationError",
    "CommandHandle",
    "CommandResult",
    "NotFoundError",
    "SandboxInfo",
]


class AuthenticationError(Exception):
    """The API key is not the platform's."""


class NotFoundError(Exception):
    """No sandbox of that id is running."""


@dataclass(frozen=True)
class SandboxInfo:
    """A running sandbox, as :meth:`AsyncSandbox.list` says it."""

    sandbox_id: str
    template: str
    metadata: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True)
class CommandResult:
    """How a command ended."""

    exit_code: int


class CommandHandle:
    """A command started in the background."""

    def __init__(
        self, process: asyncio.subprocess.Process, pumps: asyncio.Future[object]
    ) -> None:
        self._process = process
        self._pumps = pumps
        self.pid = process.pid

    async def wait(self) -> CommandResult:
        """Waits for it to end, and for everything it wrote to have been handed on."""
        await self._pumps
        status = await self._process.wait()
        return CommandResult(exit_code=128 - status if status < 0 else status)

    async def kill(self) -> None:
        """Kills it; one already ended is killed."""
        with contextlib.suppress(ProcessLookupError):
            self._process.kill()
        await self._process.wait()


class Commands:
    """What runs commands in one sandbox."""

    def __init__(self, home: Path) -> None:
        self._home = home
        self._running: dict[int, asyncio.subprocess.Process] = {}

    async def run(
        self,
        cmd: str,
        *,
        on_stdout: Callable[[bytes], Awaitable[None]],
        on_stderr: Callable[[bytes], Awaitable[None]],
    ) -> CommandHandle:
        """Starts `cmd`, a line of shell, in the background, its input open for writing."""
        if not self._home.is_dir():
            raise NotFoundError(self._home.parent.name)
        # What a command finds its own by on the machine it is on, a `coganchor` among them, is
        # the sandbox's, and never this machine's: that would be `/tmp/hmz-<uid>` with neither.
        temporary = Path(tempfile.gettempdir())
        running = temporary / "run"
        running.mkdir(mode=0o700, exist_ok=True)
        process = await asyncio.create_subprocess_exec(
            "sh",
            "-c",
            cmd,
            cwd=self._home,
            env={
                "HOME": str(self._home),
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "TMPDIR": str(temporary),
                "XDG_RUNTIME_DIR": str(running),
            },
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._running[process.pid] = process

        async def pump(
            source: asyncio.StreamReader, sink: Callable[[bytes], Awaitable[None]]
        ) -> None:
            while data := await source.read(1 << 16):
                await sink(data)

        assert process.stdout is not None
        assert process.stderr is not None
        pumps = asyncio.gather(
            pump(process.stdout, on_stdout), pump(process.stderr, on_stderr)
        )
        return CommandHandle(process, cast("asyncio.Future[object]", pumps))

    async def send_stdin(self, pid: int, data: bytes) -> None:
        """Writes to a running command's input."""
        stdin = self._running[pid].stdin
        assert stdin is not None
        stdin.write(data)
        await stdin.drain()

    async def close_stdin(self, pid: int) -> None:
        """Ends a running command's input."""
        stdin = self._running[pid].stdin
        assert stdin is not None
        stdin.close()


class AsyncSandbox:
    """One sandbox of the platform."""

    def __init__(self, at: Path) -> None:
        self.sandbox_id = at.name
        self._at = at
        self.commands = Commands(at / "home")

    @staticmethod
    def _sandboxes(endpoint: str, api_key: str) -> Path:
        platform = Path(endpoint)
        key = platform / "api-key"
        if key.is_file() and key.read_text().strip() != api_key:
            raise AuthenticationError("the API key is not this platform's")
        return platform / "sandboxes"

    @classmethod
    async def create(
        cls,
        *,
        endpoint: str,
        api_key: str,
        template: str = "base",
        metadata: Mapping[str, str] | None = None,
    ) -> AsyncSandbox:
        """Creates a sandbox, and starts it."""
        at = cls._sandboxes(endpoint, api_key) / f"sbx-{uuid.uuid4().hex[:12]}"
        (at / "home").mkdir(parents=True)
        (at / "sandbox.json").write_text(
            json.dumps({"template": template, "metadata": dict(metadata or {})})
        )
        await asyncio.sleep(0)  # as long as the platform takes
        return cls(at)

    @classmethod
    async def connect(
        cls, sandbox_id: str, *, endpoint: str, api_key: str
    ) -> AsyncSandbox:
        """The running sandbox of an id."""
        at = cls._sandboxes(endpoint, api_key) / sandbox_id
        if not (at / "sandbox.json").is_file():
            raise NotFoundError(sandbox_id)
        return cls(at)

    @classmethod
    async def list(cls, *, endpoint: str, api_key: str) -> list[SandboxInfo]:
        """Every running sandbox."""
        found: list[SandboxInfo] = []
        sandboxes = cls._sandboxes(endpoint, api_key)
        for at in sorted(sandboxes.iterdir()) if sandboxes.is_dir() else []:
            with contextlib.suppress(OSError, ValueError):
                said = json.loads((at / "sandbox.json").read_text())
                found.append(SandboxInfo(at.name, said["template"], said["metadata"]))
        return found

    async def kill(self) -> None:
        """Stops the sandbox and throws away everything in it."""
        shutil.rmtree(self._at, ignore_errors=True)
