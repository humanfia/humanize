"""The process an env backend runs in, serving it over its standard input and output.

Humanize never imports a backend into its own processes. Each process that opens environments
of a backend -- the daemon, a run, a worker -- starts one of these for it, as a child, and
calls the backend through it::

    python -m hmz.envbackends.host [--site DIR] PACKAGE

on Humanize's own interpreter: `PACKAGE` the directory holding the backend's `hmz.toml`, and
`--site` the directory what its `dependencies` name is installed into, put first on the
module path (:mod:`._loaded`). What it serves is JSON-RPC 2.0, one message a line, over the
standard input and output it was started with -- `prot/envbackend/host.openrpc.json` states
every method -- and what the backend itself prints goes to the standard error instead, so
that nothing it says can be taken for a message.

It lives exactly as long as the process that started it: it reads its standard input until
that ends, which is when its opener closes it or dies, and then gives up every call still
being carried out and exits. That is what makes the `humanize.pid` label
:func:`hmz.envbackends.sharing.labels` writes -- this process's number -- name a process alive
for as long as the run that brought the machine up: a machine whose process is gone was left
by a run that is gone too.

Every call is carried out as a task of its own on one event loop, so that a backend's methods
are called concurrently, as :class:`~hmz.envbackends.EnvBackend` says they may be. One that
carries a `token` is given up when a `cancel` notification names that token: its task is
cancelled, which is the backend's coroutine cancelled, and the call answered -32800. A line
of progress `open` is told is sent back as a `progress` notification under the call's token.
What the backend raises is answered as the flow API's error it is, by name, for the caller to
raise again; anything else as an :class:`~hmz.flows.EnvError` saying what it was.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote

import pydantic

from hmz.flows import EnvError, EnvUnavailable, ResourceUnmet
from hmz.rpc import Closed, Code, Peer, RpcError

from . import (
    CanAddress,
    CanDiscover,
    CanExec,
    CanSweep,
    Check,
    Config,
    OpenRequest,
    Sandbox,
)
from ._loaded import loaded, put_first

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from hmz.rpc import Call

    from . import EnvBackend

__all__ = ["BRIDGED", "METHODS", "bridge", "main"]

#: The target a backend that runs commands itself answers a sandbox with, for the host to
#: spell as the `exec://` target :func:`bridge` makes.
BRIDGED = "exec"

#: Every method a host serves, as `prot/envbackend/host.openrpc.json` states them.
METHODS = (
    "describe",
    "config-schema",
    "config-validate",
    "open",
    "close",
    "check",
    "sweep",
    "discover",
    "address",
)

#: What an error the backend raised is answered with: its kind, by name, is in its `data`.
FAILED = Code.CONFLICT


class _Stdio:
    """Two descriptors as one pipe: what is read, and what is written."""

    def __init__(self, read: int, write: int) -> None:
        self._read = read
        self._write = write

    def recv(self, size: int) -> bytes:
        try:
            return os.read(self._read, size)
        except OSError:
            return b""

    def sendall(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            view = view[os.write(self._write, view) :]

    def close(self) -> None:
        """Nothing: the process ends once its session has, and its descriptors with it."""


def _kind(error: BaseException) -> str:
    """The flow API's error an exception is, by name: the nearest of its classes that is."""
    import hmz.flows

    for one in type(error).__mro__:
        if (
            issubclass(one, (EnvError, ResourceUnmet))
            and getattr(hmz.flows, one.__name__, None) is one
        ):
            return one.__name__
    return "EnvError"


def _failed(error: Exception) -> RpcError:
    """What an exception out of the backend is answered with."""
    if isinstance(error, (EnvError, ResourceUnmet)):
        said = str(error) or type(error).__name__
    else:
        said = (
            f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
        )
    return RpcError(FAILED, said, {"error": _kind(error)})


def _config(backend: EnvBackend[Any], params: dict[str, Any]) -> Config:
    """A runtime's settings, read as the backend's `Config`.

    Raises:
      EnvUnavailable: If they are not what it takes.
    """
    given: object = params.get("config")
    said: dict[str, Any] = (
        dict(cast("dict[str, Any]", given)) if isinstance(given, dict) else {}
    )
    try:
        return backend.config.model_validate(said)
    except pydantic.ValidationError as why:
        name = said.get("name") or "(none)"
        raise EnvUnavailable(f"the runtime {name} cannot be read: {why}") from None


def bridge(package: Path, site: str, runtime: str, handle: str) -> str:
    """The `exec://` target a machine of a backend that runs commands itself is reached at.

    Every command coganchor runs there is put behind :mod:`hmz.envbackends.bridge`, on this
    interpreter by its absolute path, with the package, its site, the runtime and the handle.

    Args:
      package: The backend's directory.
      site: What its dependencies are installed in, or "" for nothing.
      runtime: The runtime the machine was opened from.
      handle: The machine, as its sandbox says it.
    """
    words = [sys.executable, "-m", "hmz.envbackends.bridge"]
    if site:
        words += ["--site", site]
    words += [str(package.absolute()), runtime or "-", handle, "--"]
    name = hashlib.blake2b(f"{package}/{handle}".encode(), digest_size=8).hexdigest()
    return f"exec://{BRIDGED}-{name}?" + "&".join(
        f"argv={quote(word, safe='')}" for word in words
    )


class _Served:
    """One backend, served: what each method does with it."""

    def __init__(
        self, backend: EnvBackend[Any] | None, why: str, package: Path, site: str
    ) -> None:
        self.backend = backend
        self.why = why
        self.package = package
        self.site = site

    def _held(self) -> EnvBackend[Any]:
        if self.backend is None:
            raise EnvUnavailable(self.why)
        return self.backend

    def method(
        self, name: str
    ) -> Callable[[dict[str, Any], Callable[[str], None]], Awaitable[Any]] | None:
        return {
            "describe": self.describe,
            "config-schema": self.schema,
            "config-validate": self.validate,
            "open": self.open,
            "close": self.close,
            "check": self.check,
            "sweep": self.sweep,
            "discover": self.discover,
            "address": self.address,
        }.get(name)

    async def describe(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> dict[str, Any]:
        del params, progress
        backend = self._held()
        can = [
            name
            for name, kind in (
                ("sweep", CanSweep),
                ("discover", CanDiscover),
                ("exec", CanExec),
                ("address", CanAddress),
            )
            if isinstance(backend, kind)
        ]
        return {"can": can}

    async def schema(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> dict[str, Any]:
        del params, progress
        return self._held().config.model_json_schema()

    async def validate(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> dict[str, Any]:
        del progress
        return _config(self._held(), params).model_dump(mode="json", by_alias=True)

    async def open(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> dict[str, Any]:
        backend = self._held()
        config = _config(backend, params)
        asked: object = params.get("request")
        given = cast("dict[str, Any]", asked) if isinstance(asked, dict) else {}
        try:
            req = OpenRequest.model_validate({**given, "progress": progress})
        except pydantic.ValidationError as why:
            raise EnvError(f"the request to open cannot be read: {why}") from None
        box = cast("object", await backend.open(config, req))
        if not isinstance(box, Sandbox):
            raise EnvError(f"open answered {type(box).__name__}, not a Sandbox")
        if box.target == BRIDGED:
            if not isinstance(backend, CanExec):
                raise EnvError(
                    f"open answered the target {BRIDGED}, and the backend has no exec"
                )
            target = bridge(self.package, self.site, config.name, box.handle)
            box = box.model_copy(update={"target": target})
        # What the backend left unset is left out, so that the opener reads it as unset: a
        # field of `resources` the backend did not say is one read off the machine.
        return box.model_dump(mode="json", exclude_unset=True)

    async def close(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> None:
        del progress
        try:
            box = Sandbox.model_validate(params.get("sandbox"))
        except pydantic.ValidationError as why:
            raise EnvError(f"the sandbox to close cannot be read: {why}") from None
        await self._held().close(box)

    async def check(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> dict[str, Any]:
        del progress
        backend = self._held()
        said = cast("object", await backend.check(_config(backend, params)))
        if not isinstance(said, Check):
            raise EnvError(f"check answered {type(said).__name__}, not a Check")
        return said.model_dump(mode="json")

    async def sweep(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> None:
        del progress
        backend = self._held()
        config = _config(backend, params)
        if isinstance(backend, CanSweep):
            await cast("CanSweep[Config]", backend).sweep(config)

    async def discover(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> list[dict[str, Any]]:
        del progress
        backend = self._held()
        if not isinstance(backend, CanDiscover):
            return []
        discovering = cast("CanDiscover[Config]", backend)
        source: object = params.get("source")
        # Passed only where somebody named a place, so that a backend whose `discover`
        # takes no argument is served as well.
        found = (
            await discovering.discover(source)
            if isinstance(source, str) and source
            else await discovering.discover()
        )
        return [one.model_dump(mode="json") for one in found]

    async def address(
        self, params: dict[str, Any], progress: Callable[[str], None]
    ) -> dict[str, Any]:
        del progress
        backend = self._held()
        if not isinstance(backend, CanAddress):
            raise EnvUnavailable(
                "this env backend reaches no machine nobody saved: name a runtime saved "
                "for it"
            )
        given: object = params.get("address")
        said = cast("object", await backend.address(str(given or "")))
        if not isinstance(said, Config):
            raise EnvError(f"address answered {type(said).__name__}, not a Config")
        return said.model_dump(mode="json")


async def _serve(served: _Served, read: int, write: int) -> None:
    """Serves one session, until the far end closes it."""
    loop = asyncio.get_running_loop()
    ended = asyncio.Event()
    carrying: dict[str, asyncio.Task[None]] = {}
    peer: Peer

    def progress_of(token: str) -> Callable[[str], None]:
        def told(line: str) -> None:
            with contextlib.suppress(Closed):
                peer.notify("progress", {"token": token, "line": str(line)})

        return told

    async def carried(call: Call, token: str) -> None:
        method = served.method(call.method)
        if method is None:
            call.fail(
                RpcError(Code.METHOD_NOT_FOUND, f"There is no method {call.method}.")
            )
            return
        try:
            result = await method(call.params, progress_of(token))
        except asyncio.CancelledError:
            call.fail(RpcError(Code.CANCELLED, "The call was cancelled."))
        except Exception as error:  # noqa: BLE001 -- every failure is answered
            call.fail(_failed(error))
        else:
            call.answer(result)

    def took(call: Call) -> None:
        token = call.params.get("token")
        if call.method == "cancel":
            held = carrying.get(str(token))
            if held is not None:
                held.cancel()
            return
        if call.id is None:
            return  # a notification nobody here knows
        key = str(token) if isinstance(token, str) and token else f"#{call.id}"
        task = loop.create_task(carried(call, key))
        carrying[key] = task
        task.add_done_callback(
            lambda done: carrying.pop(key, None) if carrying.get(key) is done else None
        )

    def serve(call: Call) -> None:
        loop.call_soon_threadsafe(took, call)

    def closed() -> None:
        with contextlib.suppress(
            RuntimeError
        ):  # the loop is gone, and so is everything
            loop.call_soon_threadsafe(ended.set)

    peer = Peer(_Stdio(read, write), serve, on_close=closed, name="hmz-envbackend-host")
    await ended.wait()
    for task in list(carrying.values()):
        task.cancel()
    await asyncio.gather(*carrying.values(), return_exceptions=True)


def main(argv: list[str] | None = None) -> int:
    """Serves the backend of a package until its standard input ends.

    Args:
      argv: The arguments, `[--site DIR] PACKAGE`; None for this process's own.

    Returns:
      0, once its standard input has ended.
    """
    parser = argparse.ArgumentParser(
        prog="python -m hmz.envbackends.host",
        description="Serve an env backend over JSON-RPC on standard input and output.",
    )
    parser.add_argument(
        "--site", default="", help="what its dependencies are installed in"
    )
    parser.add_argument("package", help="the directory holding its hmz.toml")
    args = parser.parse_args(argv)
    if args.site:
        put_first(args.site)
    # The messages go out of the standard output this was started with, and anything the
    # backend prints out of the standard error instead.
    write = os.dup(1)
    os.dup2(2, 1)
    try:
        backend: EnvBackend[Any] | None = loaded(Path(args.package))
        why = ""
    except Exception as error:  # noqa: BLE001 -- said to every call, rather than nothing
        backend = None
        why = f"the env backend in {args.package} cannot be loaded: {error}"
        sys.stderr.write(f"{why}\n")
    served = _Served(backend, why, Path(args.package), args.site)
    asyncio.run(_serve(served, 0, write))
    return 0


if __name__ == "__main__":
    sys.exit(main())
