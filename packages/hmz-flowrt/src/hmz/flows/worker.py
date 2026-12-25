"""Pure-protocol standalone Flow Worker (`hmz-flowrt-worker` / `python -m hmz.flows.worker`).

Implements `protocol/flow/openrpc.json` and `protocol/flow/asyncapi.yaml` (`REQ-FLOW-012`,
`REQ-FLOW-013`, `INV-FLOW-003`, `INV-FLOW-005`, `INV-FLOW-006`).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import inspect
import json
import os
import socket
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Awaitable, Mapping, Sequence

MAX_CALLBACK_BYTES: int = 65_536


class CallbackPayloadTooLargeError(ValueError):
    """Raised when an encoded `HMZ_FLOW_CALLBACK` frame exceeds 65,536 UTF-8 bytes."""


@dataclass(frozen=True)
class MachineId:
    """Canonical machine equivalence identity keyed by `(machine_id, uid)`.

    Enforces `REQ-FLOW-008` and `INV-FLOW-003`.
    """

    machine_id: str
    uid: int


def check_hard_requirements(
    required: Mapping[str, Any],
    available: Mapping[str, Any],
) -> bool:
    """Check Layer-1 hard resource/capability requirements (`REQ-FLOW-004`, `INV-FLOW-005`)."""
    req_driver = required.get("driver")
    if req_driver is not None and available.get("driver") not in (None, req_driver):
        return False

    for numeric_key in ("cpu_count", "memory", "gpu_count", "gpu_memory"):
        need = required.get(numeric_key, 0) or 0
        have = available.get(numeric_key, 0) or 0
        if need > 0 and have < need:
            return False

    req_mixins = set(required.get("mixins") or ())
    avail_mixins = set(available.get("mixins") or ())
    return req_mixins.issubset(avail_mixins)


def encode_callback(
    req_id: int | str,
    token: str,
    method: str,
    params: Mapping[str, Any],
) -> bytes:
    """Encode one `HMZ_FLOW_CALLBACK` NDJSON line and enforce the 65,536-byte cap.

    Enforces `INV-FLOW-006`.
    """
    frame = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": method,
        "token": token,
        "params": dict(params),
    }
    encoded = (json.dumps(frame, separators=(",", ":")) + "\n").encode("utf-8")
    if len(encoded) > MAX_CALLBACK_BYTES:
        msg = (
            f"HMZ_FLOW_CALLBACK frame is {len(encoded)} bytes, "
            f"exceeding the strict {MAX_CALLBACK_BYTES}-byte limit."
        )
        raise CallbackPayloadTooLargeError(msg)
    return encoded


class CallbackClient:
    """Unix-socket client for `HMZ_FLOW_CALLBACK` (`<token>:<unix-socket-path>`)."""

    def __init__(self, spec: str) -> None:
        token, sep, sock_path = spec.partition(":")
        if not sep or not token or not sock_path:
            msg = "Invalid HMZ_FLOW_CALLBACK format; expected `<token>:<unix-socket-path>`."
            raise ValueError(msg)
        self.token = token
        self.sock_path = sock_path
        self._next_id = 1

    def call(self, method: str, params: Mapping[str, Any] | None = None) -> Any:
        req_id = self._next_id
        self._next_id += 1
        payload = encode_callback(req_id, self.token, method, params or {})
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.connect(self.sock_path)
            sock.sendall(payload)
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
        if not buf:
            msg = f"Daemon closed HMZ_FLOW_CALLBACK before replying to `{method}`."
            raise RuntimeError(msg)
        reply = json.loads(buf.decode("utf-8"))
        if "error" in reply:
            raise RuntimeError(reply["error"].get("message", "Callback RPC error"))
        return reply.get("result")


def _load_manifest_and_entries(pkg_dir: Path) -> dict[str, Any]:
    manifest_path = pkg_dir / "hmz.toml"
    if not manifest_path.is_file():
        msg = f"No `hmz.toml` found in `{pkg_dir}`."
        raise FileNotFoundError(msg)
    data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("format") != "1" or data.get("type") != "flow":
        msg = f'Expected format = "1" type = "flow" in `{manifest_path}`.'
        raise ValueError(msg)
    flow_id = str(data["id"])
    raw_entries_obj: Any = data.get("entries")
    raw_entries: dict[str, Any] = (
        cast("dict[str, Any]", raw_entries_obj)
        if isinstance(raw_entries_obj, dict)
        else {}
    )
    entries: list[dict[str, str]] = [
        {
            "name": str(name),
            "description": str(cast("dict[str, Any]", meta).get("description", ""))
            if isinstance(meta, dict)
            else "",
        }
        for name, meta in raw_entries.items()
    ]
    if not entries:
        entries = [{"name": "main", "description": str(data.get("description", ""))}]
    return {
        "id": flow_id,
        "name": str(data.get("name", flow_id)),
        "description": str(data.get("description", "")),
        "entries": entries,
    }


def _load_entry_callable(pkg_dir: Path, entry_name: str) -> Any:
    init_py = pkg_dir / "__init__.py"
    if not init_py.is_file():
        msg = f"No `__init__.py` found in flow package `{pkg_dir}`."
        raise FileNotFoundError(msg)
    mod_name = f"_hmz_flow_pkg_{pkg_dir.name}"
    spec = importlib.util.spec_from_file_location(mod_name, init_py)
    if spec is None or spec.loader is None:
        msg = f"Could not load Python flow package from `{init_py}`."
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    fn = getattr(module, entry_name, None)
    if fn is None or not callable(fn):
        msg = f"Entry `{entry_name}` not found or not callable in `{init_py}`."
        raise AttributeError(msg)
    return fn


async def _await_outcome(awaitable: Awaitable[Any]) -> Any:
    return await awaitable


def _serve_stdio(pkg_dir: Path) -> int:
    cancelled = False
    try:
        iterator = iter(sys.stdin)
    except OSError:
        return 0
    while True:
        try:
            raw_line = next(iterator)
        except (StopIteration, OSError):
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            _emit(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
            )
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        raw_params: Any = req.get("params")
        params: dict[str, Any] = (
            cast("dict[str, Any]", raw_params) if isinstance(raw_params, dict) else {}
        )

        try:
            if method == "flow.describe":
                result: Any = _load_manifest_and_entries(pkg_dir)
            elif method == "flow.cancel":
                cancelled = True
                result = {"cancelled": True}
            elif method == "flow.run":
                entry_name = str(params.get("entry") or "main")
                task: Any = params.get("task", "")
                cb_spec = os.environ.get("HMZ_FLOW_CALLBACK")
                ctx: Any = CallbackClient(cb_spec) if cb_spec else {}
                fn = _load_entry_callable(pkg_dir, entry_name)
                outcome: Any = fn(task, ctx)
                if inspect.isawaitable(outcome):
                    outcome = asyncio.run(_await_outcome(outcome))
                result = {"output": outcome, "cancelled": cancelled}
            else:
                if req_id is not None:
                    _emit(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {
                                "code": -32601,
                                "message": f"Method `{method}` not found.",
                            },
                        }
                    )
                continue
        except (OSError, ValueError, RuntimeError) as exc:
            if req_id is not None:
                _emit(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32000, "message": str(exc)},
                    }
                )
            continue

        if req_id is not None:
            _emit({"jsonrpc": "2.0", "id": req_id, "result": result})

    return 0


def _emit(obj: Mapping[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the standalone format-1 flow worker."""
    parser = argparse.ArgumentParser(
        prog="hmz-flowrt-worker",
        description=(
            "Standalone format-1 flow worker speaking protocol/flow/ over stdio JSON-RPC 2.0."
        ),
    )
    parser.add_argument(
        "--package",
        default=None,
        help="Path to the format-1 flow package directory containing hmz.toml.",
    )
    parser.add_argument(
        "--flow",
        default=None,
        help="Legacy alias for --package when launched via coganchor node --cap flow.",
    )
    ns = parser.parse_args(list(argv) if argv is not None else None)
    if not ns.package and not ns.flow:
        parser.error("one of --package or --flow is required")
    return ns


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for `hmz-flowrt-worker` and `python -m hmz.flows.worker`."""
    ns = parse_args(argv)
    target = ns.package or ns.flow
    if not target:
        return 2
    pkg_dir = Path(target).resolve()
    return _serve_stdio(pkg_dir)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
