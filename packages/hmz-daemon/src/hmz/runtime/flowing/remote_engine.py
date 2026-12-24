"""Remote flow worker engine (`hmz.flows.engine.Engine`) for remote `flow_env` execution.

Architecture invariants:
  - **Bounded control callbacks (`<= 65536` bytes):** Control-plane messages (progress,
    state writes, agent turns, outworlder asks, scope grants) travel ONLY over the local
    Unix-domain socket specified by ``HMZ_FLOW_CALLBACK=<token>:<socket>`` to
    ``coganchor node`` -> ``coganchor controller`` -> ``hmz daemon``. The worker NEVER
    connects directly to ``hmz daemon`` and strictly rejects any control callback whose
    serialized payload exceeds ``MAX_CALLBACK_BYTES`` (65536 bytes).
  - **Data-plane isolation:** Bulk ``env.exec``, ``env.read``, and ``env.write`` calls
    traverse ONLY the local ``NodeFlow`` data-edge transport (gRPC + S3 / scoped edge
    socket) authorized by ``flows.grant_scope``, NEVER over ``HMZ_FLOW_CALLBACK``.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, Self, cast

from hmz.flows import (
    Env,
    EnvCollection,
    EnvError,
    EnvPoolCollection,
    ExecResult,
    Flow,
    FlowParams,
    FlowRuntimeError,
    Outworlder,
)

from .engine import define_flow, load_flow, new_outworlder

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping, Sequence

    from hmz.flows import AgentCollection, LocalEnv

__all__ = [
    "CALLBACK_ENV_VAR",
    "MAX_CALLBACK_BYTES",
    "CallbackClient",
    "CallbackPayloadTooLargeError",
    "CallbackSpec",
    "DataEdgeEnv",
    "DataEdgeTransport",
    "RemoteEngine",
    "parse_callback_env",
]

#: Environment variable injected by `coganchor node --cap flow` (`<token>:<socket>`).
CALLBACK_ENV_VAR = "HMZ_FLOW_CALLBACK"

#: Strict upper bound in bytes for any single control callback payload.
MAX_CALLBACK_BYTES = 65536

#: Error code returned by `coganchor node` when a callback exceeds `MAX_CALLBACK_BYTES`.
_HTTP_PAYLOAD_TOO_LARGE = 413


class CallbackPayloadTooLargeError(FlowRuntimeError):
    """Raised when a control callback payload exceeds ``MAX_CALLBACK_BYTES`` (65536)."""


@dataclass(frozen=True, slots=True)
class CallbackSpec:
    """Parsed ``HMZ_FLOW_CALLBACK`` specification (ephemeral 128-bit token + Unix socket)."""

    token: str
    socket_path: str


def parse_callback_env(value: str | None = None) -> CallbackSpec:
    """Parse ``HMZ_FLOW_CALLBACK=<token>:<socket>`` from ``value`` or ``os.environ``."""
    raw = os.environ.get(CALLBACK_ENV_VAR, "") if value is None else value
    token, sep, socket_path = raw.partition(":")
    if not sep or not token.strip() or not socket_path.strip():
        raise FlowRuntimeError(
            f"{CALLBACK_ENV_VAR} must be formatted as '<token>:<socket_path>', got {raw!r}"
        )
    return CallbackSpec(token=token.strip(), socket_path=socket_path.strip())


class CallbackClient:
    """Bounded Unix-domain JSON-RPC callback client over ``HMZ_FLOW_CALLBACK``.

    Never opens any TCP/network connection; talks strictly to the local ``coganchor node``
    per-flow Unix socket and enforces the ``MAX_CALLBACK_BYTES`` (65536-byte) frame limit.
    """

    def __init__(self, spec: CallbackSpec) -> None:
        self._spec = spec
        self._next_id = 0

    @property
    def spec(self) -> CallbackSpec:
        return self._spec

    def encode_request(
        self, method: str, params: Mapping[str, Any] | None = None
    ) -> bytes:
        """Serialize a control callback request and enforce the 65536-byte payload limit."""
        self._next_id += 1
        envelope = {
            "jsonrpc": "2.0",
            "id": self._next_id,
            "method": method,
            "token": self._spec.token,
            "params": dict(params or {}),
        }
        encoded = (json.dumps(envelope, separators=(",", ":")) + "\n").encode("utf-8")
        if len(encoded) > MAX_CALLBACK_BYTES:
            raise CallbackPayloadTooLargeError(
                f"control callback {method!r} payload is {len(encoded)} bytes, "
                f"exceeding the {MAX_CALLBACK_BYTES}-byte limit"
            )
        return encoded

    async def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float = 30.0,  # noqa: ASYNC109
    ) -> Any:
        """Send one bounded control callback over the local Unix socket and return its result."""
        payload = self.encode_request(method, params)
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(self._spec.socket_path),
            timeout=timeout,
        )
        try:
            writer.write(payload)
            await writer.drain()
            raw_reply = await asyncio.wait_for(reader.readline(), timeout=timeout)
        finally:
            writer.close()
            await writer.wait_closed()
        if not raw_reply:
            raise FlowRuntimeError(f"callback {method!r}: empty reply from node socket")
        reply = json.loads(raw_reply.decode("utf-8"))
        if "error" in reply and reply["error"] is not None:
            err: Any = reply["error"]
            if isinstance(err, dict):
                err_map = cast("dict[str, Any]", err)
                code: Any = err_map.get("code")
                msg = str(err_map.get("message", err_map))
            else:
                code = None
                msg = str(err)
            if code == _HTTP_PAYLOAD_TOO_LARGE:
                raise CallbackPayloadTooLargeError(msg)
            raise FlowRuntimeError(f"callback {method!r} failed ({code}): {msg}")
        return reply.get("result")


class DataEdgeTransport(Protocol):
    """Local ``NodeFlow`` data-edge transport (gRPC + S3) for bulk ``Env`` operations."""

    async def exec(
        self,
        grant: str,
        argv: Sequence[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult: ...

    async def read(self, grant: str, path: str) -> bytes: ...

    async def write(self, grant: str, path: str, data: bytes) -> None: ...


class DataEdgeEnv:
    """Remote worker ``Env`` handle routing bulk ops exclusively over the ``NodeFlow`` data edge.

    ``exec``, ``read``, and ``write`` NEVER traverse ``HMZ_FLOW_CALLBACK``; they go directly
    to the local ``NodeFlow`` data-edge transport bound to ``grant``.
    """

    default_env: ClassVar[str | None] = None

    def __init__(
        self,
        *,
        grant: str,
        workdir: str | PurePosixPath,
        transport: DataEdgeTransport,
        machine: Any = None,
    ) -> None:
        self._grant = grant
        self._workdir = PurePosixPath(workdir)
        self._transport = transport
        self._machine = machine
        self._revoked = False

    @property
    def grant(self) -> str:
        return self._grant

    @property
    def available(self) -> bool:
        return not self._revoked

    @property
    def machine(self) -> Any:
        return self._machine

    @property
    def workdir(self) -> PurePosixPath:
        return self._workdir

    def revoke(self) -> None:
        """Mark this scoped grant revoked so further data-plane calls fail immediately."""
        self._revoked = True

    def _check_active(self) -> None:
        if self._revoked:
            raise EnvError(f"data-edge scope grant {self._grant!r} has been revoked")

    async def exec(
        self,
        argv: Sequence[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult:
        self._check_active()
        return await self._transport.exec(
            self._grant, argv, timeout=timeout, check=check
        )

    async def read(self, path: str) -> bytes:
        self._check_active()
        return await self._transport.read(self._grant, path)

    async def write(self, path: str, data: bytes) -> None:
        self._check_active()
        await self._transport.write(self._grant, path, data)

    async def release(self) -> None:
        self.revoke()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        del exc


class RemoteEngine:
    """``hmz.flows.engine.Engine`` implementation for remote ``flow_env`` workers.

    Separates bounded control callbacks (``CallbackClient`` over ``HMZ_FLOW_CALLBACK``)
    from bulk environment I/O (``DataEdgeEnv`` over the local ``NodeFlow`` data edge).
    """

    def __init__(
        self,
        *,
        callback: CallbackClient,
        data_edge: DataEdgeTransport,
        default_env: DataEdgeEnv | None = None,
    ) -> None:
        self._callback = callback
        self._data_edge = data_edge
        self._default_env = default_env

    @classmethod
    def from_env(
        cls,
        *,
        data_edge: DataEdgeTransport,
        default_env: DataEdgeEnv | None = None,
        callback_value: str | None = None,
    ) -> RemoteEngine:
        """Construct a ``RemoteEngine`` from ``HMZ_FLOW_CALLBACK`` and a data-edge transport."""
        spec = parse_callback_env(callback_value)
        return cls(
            callback=CallbackClient(spec),
            data_edge=data_edge,
            default_env=default_env,
        )

    @property
    def callback(self) -> CallbackClient:
        return self._callback

    @property
    def data_edge(self) -> DataEdgeTransport:
        return self._data_edge

    def bind_env(
        self,
        grant: str,
        workdir: str | PurePosixPath,
        *,
        machine: Any = None,
    ) -> DataEdgeEnv:
        """Create a scoped ``DataEdgeEnv`` bound to a controller-authorized ``grant``."""
        return DataEdgeEnv(
            grant=grant,
            workdir=workdir,
            transport=self._data_edge,
            machine=machine,
        )

    async def send_callback(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float = 30.0,  # noqa: ASYNC109
    ) -> Any:
        """Send a bounded control callback over ``HMZ_FLOW_CALLBACK``."""
        return await self._callback.call(method, params, timeout=timeout)

    # -- hmz.flows.engine.Engine protocol methods --

    def define_flow(
        self,
        fn: Callable[..., Coroutine[Any, Any, Any]],
        /,
        *,
        agents: type[AgentCollection] | None,
        envs: type[EnvCollection] | None,
        params: type[FlowParams] | None,
        name: str | None,
        description: str | None,
        hidden: bool,
        resumable: bool,
        caller_globals: Mapping[str, Any],
        caller_locals: Mapping[str, Any],
        pools: type[EnvPoolCollection] | None,
        env: type[LocalEnv] | None = None,
    ) -> Flow:
        return define_flow(
            fn,
            agents=agents,
            envs=envs,
            params=params,
            name=name,
            description=description,
            hidden=hidden,
            resumable=resumable,
            caller_globals=caller_globals,
            caller_locals=caller_locals,
            pools=pools,
            env=env,
        )

    def load_flow(self, ref: str, /, *, caller_globals: Mapping[str, Any]) -> Flow:
        return load_flow(ref, caller_globals=caller_globals)

    def current_env(self) -> Env:
        if self._default_env is None:
            raise FlowRuntimeError("no default flow_env bound on RemoteEngine")
        return cast("Env", self._default_env)

    def new_outworlder(self) -> Outworlder:
        return new_outworlder()
