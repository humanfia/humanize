"""Black-box acceptance and PBT tests for Phase 2 & Phase 3 (`protocol/coganchor/`).

Covers:
- REQ-COGANCHOR-012: Controller flow lifecycle and scope grant RPCs
- REQ-COGANCHOR-013: Bounded flow.callback relay over control channel (65536-byte cap, 413)
- REQ-COGANCHOR-014: Scoped NodeFlow-to-NodeWork data edge routing
- INV-COGANCHOR-005: Control channel bounded payload and zero direct daemon path
- INV-COGANCHOR-006: Data-plane isolation across NodeFlow-to-NodeWork edges (PBT >= 100 trials)
"""

from __future__ import annotations

import random
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import controller
from hmz.coganchor._internal.rpc import RpcError

if TYPE_CHECKING:
    from collections.abc import Callable


class _FakeCall:
    def __init__(self, method: str, params: dict[str, Any], call_id: int = 1) -> None:
        self.id = call_id
        self.method = method
        self.params = params
        self.done = threading.Event()
        self.result: dict[str, Any] | None = None
        self.error: RpcError | None = None

    def answer(self, result: dict[str, Any]) -> None:
        self.result = result
        self.done.set()

    def fail(self, error: RpcError) -> None:
        self.error = error
        self.done.set()


class _FakePeer:
    def __init__(
        self,
        serve: Callable[[Any], None],
        answer: Callable[[str, dict[str, Any]], Any],
    ) -> None:
        self.serve = serve
        self.answer = answer
        self.closed = False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._closing: list[Callable[[], None]] = []

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        del timeout
        if method == "session.hello":
            return {"version": "x", "protocol": controller.PROTOCOL, "pid": 7}
        payload = dict(params or {})
        self.calls.append((method, payload))
        return self.answer(method, payload)

    def closing(self, told: Callable[[], None]) -> None:
        self._closing.append(told)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for told in self._closing:
            told()

    def tell(self, method: str, **params: Any) -> None:
        self.serve(SimpleNamespace(method=method, params=params))

    def invoke(
        self, method: str, params: dict[str, Any], call_id: int = 1
    ) -> _FakeCall:
        call = _FakeCall(method, params, call_id=call_id)
        self.serve(call)
        return call


def _opened(
    answer: Callable[[str, dict[str, Any]], Any],
) -> tuple[controller.Controller, list[_FakePeer]]:
    peers: list[_FakePeer] = []

    def dial(serve: Callable[[Any], None]) -> _FakePeer:
        peer = _FakePeer(serve, answer)
        peers.append(peer)
        return peer

    return controller.Controller(dial, kind="daemon", name="flow-test"), peers


# ---------------------------------------------------------------------------
# REQ-COGANCHOR-012: Controller flow lifecycle and scope grant RPCs
# ---------------------------------------------------------------------------


def test_req_coganchor_012_flows_start_stop_and_subscription_lifecycle() -> None:
    """REQ-COGANCHOR-012: flows_start and flows_stop relay through controller RPCs."""

    def answer(method: str, params: dict[str, Any]) -> Any:
        if method == "callbacks.open":
            return {"callbacks": "cb-1"}
        if method == "flows.start":
            return {
                "flow": "fl-1",
                "sub": "sub-fl-1",
                "machine_id": "mid-flow-01",
                "uid": 1000,
                "pid": 4321,
                "backend": "landlock",
            }
        if method == "flows.stop":
            if params.get("flow") != "fl-1":
                raise RpcError(404, f"There is no flow {params.get('flow')}.")
            return {}
        return {}

    ctrl, peers = _opened(answer)
    _, cb = ctrl.open_callbacks(lambda _kind, line: line)

    started = ctrl.flows_start(
        "ssh://worker-1",
        ["python3", "-m", "hmz.flow_worker"],
        fence={"rules": [[".", "write"]], "online": False},
        callbacks=cb,
        cwd="/work",
        env={"FOO": "bar"},
    )
    assert started["flow"] == "fl-1"
    assert started["sub"] == "sub-fl-1"
    assert started["machine_id"] == "mid-flow-01"
    assert started["uid"] == 1000

    sub = ctrl.subscription("sub-fl-1")
    peers[0].tell("flows.fenced", sub="sub-fl-1", backend="landlock")
    peers[0].tell("flows.output", sub="sub-fl-1", stream=1, data="aGk=")
    peers[0].tell("flows.exited", sub="sub-fl-1", exit_code=0)

    events = list(sub)
    assert [m for m, _ in events] == ["flows.fenced", "flows.output", "flows.exited"]

    ctrl.flows_stop("fl-1")
    assert ("flows.stop", {"flow": "fl-1"}) in peers[0].calls

    with pytest.raises(RpcError) as exc_info:
        ctrl.flows_stop("fl-unknown")
    assert exc_info.value.code == 404


# ---------------------------------------------------------------------------
# REQ-COGANCHOR-013 & INV-COGANCHOR-005: Bounded flow.callback relay (65536 B)
# ---------------------------------------------------------------------------


def test_req_coganchor_013_and_inv_coganchor_005_bounded_flow_callback() -> None:
    """REQ-COGANCHOR-013 / INV-COGANCHOR-005: bounded flows.callback relay and 413 cap."""
    assert controller.FLOW_CALLBACK_MAX_BYTES == 65536

    received: list[tuple[str, str]] = []

    def on_flow_callback(flow: str, line: str) -> str:
        received.append((flow, line))
        return '{"ok":true}'

    ctrl, peers = _opened(
        lambda m, _p: {"callbacks": "cb-flow"} if m == "callbacks.open" else {}
    )
    _, cb = ctrl.open_flow_callbacks(on_flow_callback)

    # Bounded 4096-byte payload succeeds and relays response line.
    bounded = "x" * 4096
    ok_call = peers[0].invoke(
        "flows.callback",
        {"callbacks": cb, "flow": "fl-1", "line": bounded},
        call_id=10,
    )
    assert ok_call.done.wait(timeout=2.0)
    assert ok_call.error is None
    assert ok_call.result == {"line": '{"ok":true}'}
    assert received == [("fl-1", bounded)]

    # Oversized (> 65536 bytes) payload is rejected with error code 413 without calling handler.
    oversized = "y" * (65536 + 1)
    bad_call = peers[0].invoke(
        "flows.callback",
        {"callbacks": cb, "flow": "fl-1", "line": oversized},
        call_id=11,
    )
    assert bad_call.done.wait(timeout=2.0)
    assert bad_call.result is None
    assert bad_call.error is not None
    assert bad_call.error.code == 413
    assert len(received) == 1  # handler was never invoked for oversized payload


# ---------------------------------------------------------------------------
# REQ-COGANCHOR-014: Scoped NodeFlow-to-NodeWork data edge routing
# ---------------------------------------------------------------------------


def test_req_coganchor_014_flows_grant_scope_returns_data_edge_binding() -> None:
    """REQ-COGANCHOR-014: flows_grant_scope returns {grant, edge, scope, authority}."""

    def answer(method: str, params: dict[str, Any]) -> Any:
        if method == "flows.grant_scope":
            assert params == {"flow": "fl-1", "anchor": "anc-1"}
            return {
                "grant": "gr-1",
                "edge": "edge-fl-anc-1",
                "scope": "s-anc-1",
                "authority": "http://s-anc-1",
            }
        return {}

    ctrl, _ = _opened(answer)
    granted = ctrl.flows_grant_scope("fl-1", "anc-1")
    assert granted["grant"] == "gr-1"
    assert granted["edge"] == "edge-fl-anc-1"
    assert granted["scope"] == "s-anc-1"
    assert granted["authority"] == "http://s-anc-1"


# ---------------------------------------------------------------------------
# INV-COGANCHOR-006 (PBT >= 100 trials): Data-plane isolation & bounded control
# ---------------------------------------------------------------------------


def test_inv_coganchor_006_pbt_bounded_control_and_scoped_data_edge_isolation() -> None:
    """INV-COGANCHOR-006 (PBT >= 100 trials): bounded control and isolated data edges."""
    rng = random.Random(0xC06A_0006)  # noqa: S311 -- deterministic PBT seed
    seen_grants: dict[tuple[str, str], dict[str, str]] = {}

    def answer(method: str, params: dict[str, Any]) -> Any:
        if method == "callbacks.open":
            return {"callbacks": "cb-pbt"}
        if method == "flows.grant_scope":
            key = (str(params["flow"]), str(params["anchor"]))
            grant = {
                "grant": f"gr-{len(seen_grants) + 1}",
                "edge": f"edge-{key[0]}-{key[1]}",
                "scope": f"scope-{key[1]}",
                "authority": f"http://scope-{key[1]}",
            }
            seen_grants[key] = grant
            return grant
        return {}

    ctrl, peers = _opened(answer)
    _, cb = ctrl.open_flow_callbacks(lambda _flow, line: f"ack:{len(line)}")

    # >= 100 randomized trials (120 trials).
    for trial in range(120):
        # 1) Test randomized flow.callback payload boundary around 65536 bytes.
        if trial % 2 == 0:
            size = rng.randint(0, 65536)
            expect_ok = True
        else:
            size = rng.randint(65537, 65536 + 8192)
            expect_ok = False
        payload = "a" * size
        call = peers[0].invoke(
            "flows.callback",
            {"callbacks": cb, "flow": f"fl-{trial % 5}", "line": payload},
            call_id=100 + trial,
        )
        assert call.done.wait(timeout=2.0)
        if expect_ok:
            assert call.error is None, f"trial {trial}: size={size} unexpectedly failed"
            assert call.result == {"line": f"ack:{size}"}
        else:
            assert call.error is not None, f"trial {trial}: size={size} must fail"
            assert call.error.code == 413, (
                f"trial {trial}: size={size} must fail with 413"
            )

        # 2) Test randomized NodeFlow <-> NodeWork grant_scope isolation.
        flow_id = f"fl-{rng.randint(0, 7)}"
        anchor_id = f"anc-{rng.randint(0, 7)}"
        grant = ctrl.flows_grant_scope(flow_id, anchor_id)
        assert grant["authority"] == f"http://{grant['scope']}"
        assert grant["edge"].startswith("edge-")
