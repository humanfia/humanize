"""Black-box unit tests for Python machine identity propagation (`REQ-COGANCHOR-006`)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from hmz.coganchor import controller
from hmz.coganchor.opened import Opened

if TYPE_CHECKING:
    from collections.abc import Callable


class _FakePeer:
    def __init__(
        self,
        serve: Callable[[Any], None],
        answer: Callable[[str, dict[str, Any]], Any],
    ) -> None:
        self.serve = serve
        self.answer = answer
        self.closed = False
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
        return self.answer(method, params or {})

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


def _opened(**by_method: Any) -> controller.Controller:
    def dial(serve: Callable[[Any], None]) -> _FakePeer:
        return _FakePeer(
            serve, lambda method, _params: by_method.get(method.replace(".", "_"), {})
        )

    return controller.Controller(dial, kind="daemon", name="test")


def test_req_coganchor_006_targets_check_and_anchors_open_info_surface_identity() -> (
    None
):
    """REQ-COGANCHOR-006: Python Controller surfaces machine_id and uid."""
    held = _opened(
        targets_check={
            "hostname": "devbox",
            "platform": "linux",
            "pid": 42,
            "exports": [],
            "fence": {"fs": True, "net": True},
            "machine_id": "mid-devbox-01",
            "uid": 1000,
        },
        anchors_open={
            "anchor": "a1",
            "machine_id": "mid-devbox-01",
            "uid": 1000,
        },
    )

    checked = held.targets_check("ssh://devbox")
    assert checked["machine_id"] == "mid-devbox-01"
    assert checked["uid"] == 1000

    # Backwards-compatible handle helper still returns the anchor handle string.
    assert held.anchors_open("ssh://devbox", []) == "a1"

    # Detailed helper surfaces machine_id and uid alongside anchor handle.
    info = held.anchors_open_info("ssh://devbox", [])
    assert info["anchor"] == "a1"
    assert info["machine_id"] == "mid-devbox-01"
    assert info["uid"] == 1000


def test_req_coganchor_006_opened_anchor_exposes_machine_id_and_uid(
    monkeypatch: Any,
) -> None:
    """REQ-COGANCHOR-006: Opened.open captures machine_id and uid from anchors.open."""
    held = _opened(
        anchors_open={
            "anchor": "a9",
            "machine_id": "mid-host-99",
            "uid": 1042,
        }
    )

    def _connect(_kind: object) -> object:
        return held

    monkeypatch.setattr(controller, "connect", _connect)

    with Opened.open("local", [("/w", "/tmp")]) as anchor:
        assert anchor.anchor == "a9"
        assert anchor.machine_id == "mid-host-99"
        assert anchor.uid == 1042
