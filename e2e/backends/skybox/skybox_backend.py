"""Sandboxes of a platform only its SDK reaches, each command run through it: a `CanExec` backend.

The second worked example of `docs/builder/env-backends.md`, written the way a backend for an
E2B-style platform is: no command line enters its sandboxes, so `open` answers the target
`exec`, and hmz reaches the sandbox through its bridge -- a process that loads this module and
calls :meth:`SkyboxBackend.exec` for each command coganchor runs there. The SDK here is
`skysdk`, a stand-in beside this module that runs offline; a real backend imports its
platform's and names it under `dependencies` in its `hmz.toml`.

The bridge is a process of its own, started by coganchor, handed the package, the runtime's
name and the sandbox's handle and nothing else: not the runtime's settings. So `open` keeps what
`exec` and `close` need -- the endpoint, the API key, the sandbox's id -- in a file of this
user's alone, and the handle is that file's path: the key never shows in a list of processes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field
from skysdk import AsyncSandbox, AuthenticationError, NotFoundError

from hmz.envbackends import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Sandbox,
    Sink,
    hints,
    sharing,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, AsyncIterator, Sequence

#: The label a sandbox carries the name `open` was asked under in: what makes `open` idempotent.
NAME = "skybox.name"


class SkyboxConfig(Config):
    """One account of the platform: where it is, the key it takes, what sandboxes start from."""

    endpoint: str = Field(json_schema_extra=hints(label="Endpoint", order=0))
    api_key: str = Field(
        default="", json_schema_extra=hints(label="API key", order=1, secret=True)
    )
    template: str = Field(
        default="base", json_schema_extra=hints(label="Template", order=2)
    )


def _records() -> Path:
    """Where what a sandbox is reached by is kept: this user's alone."""
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    at = Path(state) / "skybox"
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    return at


def _kept(config: SkyboxConfig, sandbox_id: str) -> str:
    """Keeps what a sandbox is reached by; the path it is kept at, which is the handle."""
    record = _records() / f"{sandbox_id}.json"
    said = {"endpoint": config.endpoint, "api_key": config.api_key, "id": sandbox_id}
    descriptor = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as held:
        json.dump(said, held)
    return str(record)


def _read(handle: str) -> dict[str, str]:
    """What a sandbox is reached by, as :func:`_kept` kept it."""
    return json.loads(Path(handle).read_text())


def _there(endpoint: str) -> bool:
    """Whether the stand-in's platform is there: a directory. A real SDK pings its API."""
    return Path(endpoint).is_dir()


def _forget(handle: str) -> None:
    """Throws away what a sandbox gone was reached by."""
    Path(handle).unlink(missing_ok=True)


async def _connected(handle: str) -> AsyncSandbox:
    """The sandbox a handle names.

    Raises:
      EnvUnavailable: If it is gone.
      EnvConnectionError: If the platform will not have the key.
    """
    try:
        said = _read(handle)
        return await AsyncSandbox.connect(
            said["id"], endpoint=said["endpoint"], api_key=said["api_key"]
        )
    except (OSError, ValueError, KeyError, NotFoundError) as error:
        raise EnvUnavailable(f"skybox: the sandbox of {handle} is gone") from error
    except AuthenticationError as error:
        raise EnvConnectionError(f"skybox: {error}") from error


def _under_home(workdir: str) -> str:
    """A workdir as `mkdir` in the home takes it: `~/a` is `a`, and an absolute one itself."""
    return workdir if workdir.startswith("/") else workdir[1:].lstrip("/") or "."


async def _nothing() -> AsyncIterator[bytes]:
    """No input at all."""
    return
    yield b""


async def _dropped(data: bytes) -> None:
    """Output nobody reads."""
    del data


class SkyboxBackend:
    """Sandboxes of the platform, one per environment."""

    config = SkyboxConfig

    async def open(self, config: SkyboxConfig, req: OpenRequest) -> Sandbox:
        """Creates the role's sandbox, or answers the one already created under its name."""
        try:
            running = await AsyncSandbox.list(
                endpoint=config.endpoint, api_key=config.api_key
            )
            found = next(
                (one for one in running if one.metadata.get(NAME) == req.name), None
            )
            if found is not None:
                sandbox = await AsyncSandbox.connect(
                    found.sandbox_id, endpoint=config.endpoint, api_key=config.api_key
                )
            else:
                if req.progress is not None:
                    req.progress(f"creating a sandbox from {config.template}")
                share = sharing.Share(cpus=None, memory=None)
                labels = sharing.labels(config.name, req.role, share, req.labels)
                sandbox = await AsyncSandbox.create(
                    endpoint=config.endpoint,
                    api_key=config.api_key,
                    template=config.template,
                    metadata={**labels, NAME: req.name},
                )
            handle = _kept(config, sandbox.sandbox_id)
            # The workdir is there once `open` answers: a sandbox starts empty, so it is made,
            # `~` the sandbox's own home -- which is how hmz reads it there too.
            status = await self.exec(
                handle,
                ["sh", "-c", 'cd && mkdir -p -- "$1"', "sh", _under_home(req.workdir)],
                _nothing(),
                _dropped,
                _dropped,
            )
        except AuthenticationError as error:
            raise EnvConnectionError(f"skybox@{config.name}: {error}") from error
        except (OSError, NotFoundError) as error:
            raise EnvUnavailable(f"skybox@{config.name}: {error}") from error
        if status:
            # Never left running for nobody: no sandbox is answered, so no close comes.
            await sandbox.kill()
            _forget(handle)
            raise EnvUnavailable(f"skybox@{config.name}: cannot make {req.workdir}")
        return Sandbox(handle=handle, target="exec", workdir=req.workdir)

    async def exec(
        self,
        handle: str,
        argv: Sequence[str],
        stdin: AsyncIterable[bytes],
        stdout: Sink,
        stderr: Sink,
    ) -> int:
        """Runs a command in the sandbox through the SDK, streaming both ways."""
        sandbox = await _connected(handle)
        command = await sandbox.commands.run(
            shlex.join(argv), on_stdout=stdout, on_stderr=stderr
        )

        async def feed() -> None:
            with contextlib.suppress(OSError):
                async for chunk in stdin:
                    await sandbox.commands.send_stdin(command.pid, chunk)
                await sandbox.commands.close_stdin(command.pid)

        feeding = asyncio.ensure_future(feed())
        try:
            return (await command.wait()).exit_code
        finally:
            # Cancelled -- whoever ran the bridge is gone -- it is killed in the sandbox.
            feeding.cancel()
            await command.kill()

    async def close(self, sandbox: Sandbox) -> None:
        """Kills the sandbox; one already gone is closed."""
        with contextlib.suppress(EnvUnavailable, EnvConnectionError):
            await (await _connected(sandbox.handle)).kill()
        _forget(sandbox.handle)

    async def sweep(self, config: SkyboxConfig) -> None:
        """Kills every sandbox of this user's whose run died, as their labels tell."""
        try:
            running = await AsyncSandbox.list(
                endpoint=config.endpoint, api_key=config.api_key
            )
        except (AuthenticationError, OSError):
            return  # opening says why
        for one in running:
            if sharing.stale(sharing.allocation(one.sandbox_id, one.metadata)):
                with contextlib.suppress(NotFoundError, OSError):
                    left = await AsyncSandbox.connect(
                        one.sandbox_id, endpoint=config.endpoint, api_key=config.api_key
                    )
                    await left.kill()
                _forget(str(_records() / f"{one.sandbox_id}.json"))

    async def check(self, config: SkyboxConfig) -> Check:
        """Asks the platform for its sandboxes, which takes the key."""
        if not _there(config.endpoint):
            return Check(ok=False, message=f"there is no platform at {config.endpoint}")
        try:
            running = await AsyncSandbox.list(
                endpoint=config.endpoint, api_key=config.api_key
            )
        except (AuthenticationError, OSError) as error:
            return Check(ok=False, message=str(error))
        return Check(ok=True, message=f"{len(running)} sandboxes running")
